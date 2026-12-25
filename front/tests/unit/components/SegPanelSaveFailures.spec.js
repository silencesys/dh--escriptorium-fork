// SegPanel pulls in paper.js via baseline.editor.js, which doesn't initialise under
// jsdom -- we only exercise the save/report methods, so stub the module out.
jest.mock("../../../src/baseline.editor.js", () => ({ Segmenter: class {} }));
// keep the retry semantics themselves in retry.spec.js; here we just want to know
// that the save paths go through it, without waiting for real backoffs
jest.mock("../../../src/editor/util/retry", () => ({
    withRetry: jest.fn((fn) => fn()),
}));

import UndoManager from "undo-manager";
import SegPanelComponent from "../../../vue/components/SegPanel.vue";
import { withRetry } from "../../../src/editor/util/retry";

// SegPanel is declared with Vue.extend, so the default export is a constructor and
// the methods hang off its options
const SegPanel = { methods: SegPanelComponent.options.methods };

const httpError = (status) => ({ response: { status } });

/**
 * A stand-in for the component instance: the methods under test only touch the
 * store, the alert action and the segmenter.
 */
const makeContext = ({ dispatch, regions = [] } = {}) => ({
    add: jest.fn(),
    $store: {
        dispatch: dispatch || jest.fn().mockResolvedValue({}),
        commit: jest.fn(),
        state: {
            parts: { pk: 1 },
            regions: { all: [] },
            transcriptions: { selectedTranscription: 1 },
        },
    },
    segmenter: {
        regions,
        loadRegion: jest.fn(),
        refreshRegionSavedState: jest.fn(),
    },
    reportSaveFailure: SegPanel.methods.reportSaveFailure,
    pendingSave: Promise.resolve(),
});

// a region as the segmenter hands it over: already drawn, not yet persisted
const unsavedRegion = () => ({
    id: undefined,
    box: [[0, 0], [0, 10], [10, 10], [10, 0]],
    type: "Form-Field",
    context: { pk: null },
});

describe("SegPanel save failures", () => {
    beforeEach(() => {
        jest.clearAllMocks();
        jest.spyOn(console, "error").mockImplementation(() => {});
    });

    afterEach(() => {
        console.error.mockRestore();
    });

    describe("reportSaveFailure", () => {
        it("raises an alert instead of only logging", () => {
            const ctx = makeContext();

            SegPanel.methods.reportSaveFailure.call(ctx, "region", httpError(500));

            expect(ctx.add).toHaveBeenCalledTimes(1);
            const alert = ctx.add.mock.calls[0][0];
            expect(alert.color).toBe("alert");
            expect(alert.message).toContain("region");
        });

        it("includes the status code when there is one", () => {
            const ctx = makeContext();

            SegPanel.methods.reportSaveFailure.call(ctx, "region", httpError(503));

            expect(ctx.add.mock.calls[0][0].message).toContain("503");
        });

        it("still reports when there is no response to read a status from", () => {
            const ctx = makeContext();

            SegPanel.methods.reportSaveFailure.call(ctx, "line", new Error("boom"));

            expect(ctx.add).toHaveBeenCalledTimes(1);
            expect(ctx.add.mock.calls[0][0].message).toContain("line");
        });

        it("names the action, so a failed delete doesn't read as a failed save", () => {
            const ctx = makeContext();

            SegPanel.methods.reportSaveFailure.call(
                ctx,
                "region",
                httpError(500),
                "delete",
            );

            expect(ctx.add.mock.calls[0][0].message).toContain("delete");
        });
    });

    describe("bulkCreate for regions", () => {
        it("assigns the returned pk when the create succeeds", async () => {
            const dispatch = jest.fn().mockResolvedValue({ pk: 42 });
            const ctx = makeContext({ dispatch });
            const data = { regions: [unsavedRegion()] };

            await SegPanel.methods.bulkCreate.call(ctx, data, false);

            expect(data.regions[0].context.pk).toBe(42);
            expect(ctx.add).not.toHaveBeenCalled();
        });

        it("goes through withRetry", async () => {
            const ctx = makeContext();

            await SegPanel.methods.bulkCreate.call(
                ctx,
                { regions: [unsavedRegion()] },
                false,
            );

            expect(withRetry).toHaveBeenCalled();
        });

        it("alerts the user when the region cannot be saved", async () => {
            // this is the reported bug: the region stays on the canvas, so without
            // an alert it looks saved and is only found missing on the next load
            const dispatch = jest.fn().mockRejectedValue(httpError(500));
            const ctx = makeContext({ dispatch });
            const data = { regions: [unsavedRegion()] };

            await SegPanel.methods.bulkCreate.call(ctx, data, false);

            expect(ctx.add).toHaveBeenCalledTimes(1);
            expect(ctx.add.mock.calls[0][0].color).toBe("alert");
            // and it is still marked unsaved, which is what dashes its outline
            expect(data.regions[0].context.pk).toBeNull();
            expect(ctx.segmenter.refreshRegionSavedState).toHaveBeenCalled();
        });

        it("does not abandon the remaining regions after one fails", async () => {
            const dispatch = jest
                .fn()
                .mockRejectedValueOnce(httpError(500))
                .mockResolvedValue({ pk: 7 });
            const ctx = makeContext({ dispatch });
            const data = { regions: [unsavedRegion(), unsavedRegion()] };

            await SegPanel.methods.bulkCreate.call(ctx, data, false);

            expect(data.regions[0].context.pk).toBeNull();
            expect(data.regions[1].context.pk).toBe(7);
        });
    });

    describe("onKeyUp", () => {
        const undone = (state) => {
            const undo = jest.fn();
            SegPanel.methods.onKeyUp.call({ undo, ...state }, { ctrlKey: true, key: "z" });
            return undo.mock.calls.length;
        };

        it("undoes with Ctrl+Z, unless the panel is disabled or shortcuts are blocked", () => {
            expect(undone({ blockShortcuts: false, disabled: false })).toBe(1);
            // e.g. while the image is segmented
            expect(undone({ blockShortcuts: false, disabled: true })).toBe(0);
            expect(undone({ blockShortcuts: true, disabled: false })).toBe(0);
        });
    });

    describe("merge", () => {
        it("waits until the lines are saved", async () => {
            let saved;
            const ctx = makeContext({
                dispatch: jest.fn().mockRejectedValue(new Error("stop here")),
            });
            const line = { context: { pk: null } };
            SegPanel.methods.queueSave.call(ctx, () => new Promise((resolve) => (saved = resolve)));

            const merge = SegPanel.methods.merge.call(ctx, { lines: [line] });
            await new Promise((resolve) => setTimeout(resolve));
            expect(ctx.$store.dispatch).not.toHaveBeenCalled();

            line.context.pk = 5; // was created now
            saved();
            await expect(merge).rejects.toThrow("stop here");
            expect(ctx.$store.dispatch.mock.calls[0]).toEqual([
                "lines/merge", { pks: [5], transcription: 1 },
            ]);
        });
    });

    describe("saveChanges", () => {
        const makeEditor = () => {
            const log = [];
            const all = [];
            const dispatch = jest.fn(async (action, arg) => {
                await new Promise((resolve) => setTimeout(resolve));
                log.push([action, arg.pk ?? arg, arg.box]);
                if (action === "regions/create") {
                    all.push({ pk: 10 + all.length, box: arg.box });
                    return all[all.length - 1];
                }
                return { pk: arg.pk, box: arg.box };
            });
            const ctx = makeContext({ dispatch });
            ctx.$store.state.regions.all = all;
            ctx.undoManager = new UndoManager();
            ctx.refreshHistoryBtns = jest.fn();
            Object.entries(SegPanel.methods).forEach(([name, method]) => {
                ctx[name] = ctx[name] || method.bind(ctx);
            });
            return { ctx, log };
        };

        it("does not create a region twice if it is changed while it is saved", async () => {
            const { ctx, log } = makeEditor();
            const context = { pk: null };

            ctx.saveChanges({ regions: [{ context, box: ["a"] }] });
            ctx.saveChanges({ regions: [{ context, box: ["b"] }] });
            await ctx.pendingSave;

            expect(log).toEqual([
                ["regions/create", expect.anything(), ["a"]],
                ["regions/update", 10, ["b"]],
            ]);
        });

        it("undoes one change after the other", async () => {
            const { ctx, log } = makeEditor();
            const context = { pk: null };
            ctx.saveChanges({ regions: [{ context, box: ["a"] }] });
            ctx.saveChanges({ regions: [{ context, box: ["b"] }] });

            ctx.undoManager.undo();
            ctx.undoManager.undo();
            await ctx.pendingSave;

            expect(log.slice(2)).toEqual([
                ["regions/update", 10, ["a"]],
                ["regions/delete", 10, undefined],
            ]);
        });

        it("does not save to another image", async () => {
            const { ctx, log } = makeEditor();

            ctx.saveChanges({ regions: [{ context: { pk: null }, box: ["a"] }] });
            ctx.$store.state.parts.pk = 2;
            await ctx.pendingSave;

            expect(log).toEqual([]);
            expect(ctx.add).toHaveBeenCalledTimes(1);
        });
    });

    describe("deleteRegion", () => {
        it("removes the region from the canvas once the delete succeeds", async () => {
            const segRegion = { context: { pk: 3 }, remove: jest.fn() };
            const ctx = makeContext({ regions: [segRegion] });

            await SegPanel.methods.deleteRegion.call(ctx, { context: { pk: 3 } });

            expect(segRegion.remove).toHaveBeenCalled();
            expect(ctx.add).not.toHaveBeenCalled();
        });

        it("keeps the region on the canvas when the delete fails", async () => {
            // the dispatch used not to be awaited, so the rejection escaped the
            // try/catch and the region was removed while still in the database
            const segRegion = { context: { pk: 3 }, remove: jest.fn() };
            const dispatch = jest.fn().mockRejectedValue(httpError(500));
            const ctx = makeContext({ dispatch, regions: [segRegion] });

            await SegPanel.methods.deleteRegion.call(ctx, { context: { pk: 3 } });

            expect(segRegion.remove).not.toHaveBeenCalled();
            expect(ctx.add).toHaveBeenCalledTimes(1);
        });
    });
});
