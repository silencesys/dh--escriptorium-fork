jest.mock("@recogito/recogito-js", () => ({ Recogito: jest.fn() }));
jest.mock("floating-vue", () => ({ Dropdown: {} }));

import DiploPanel from "../../../vue/components/DiploPanel.vue";
import { Recogito } from "@recogito/recogito-js";

const { methods } = DiploPanel;

describe("DiploPanel text annotations", () => {
    afterEach(() => {
        document.body.innerHTML = "";
    });

    it("only deletes annotations whose highlighted text was erased", () => {
        document.body.innerHTML =
            '<div data-line-pk="5"><span class="r6o-annotation" data-id="1">a</span></div>';
        const ctx = {
            $refs: { saveNotif: document.createElement("div"), diplomaticLines: document.body },
            updatedLines: [],
            addToList: jest.fn(),
            removeEmptyHighlights: jest.fn(),
            bulkUpdate: () => Promise.resolve(0),
            bulkCreate: jest.fn(),
            // 1 is still there, 2 was erased, 3 could not be highlighted,
            // the line of 4 was joined or deleted
            allTextAnnotations: [
                { pk: 1, start_line: 5 },
                { pk: 2, start_line: 5 },
                { pk: 3, start_line: 5 },
                { pk: 4, start_line: 6 },
            ],
            shownAnnotations: new Set([1, 2, 4]),
            deleteTextAnnotation: jest.fn(),
        };
        methods.save.call(ctx);
        expect(ctx.deleteTextAnnotation.mock.calls).toEqual([[2]]);
    });

    it("replaces the temporary annotation of recogito with the saved one", async () => {
        const handlers = {};
        const calls = [];
        Recogito.mockImplementation(() => ({
            _appContainerEl: document.createElement("div"),
            on: (name, handler) => (handlers[name] = handler),
            addAnnotation: (a) => calls.push(["add", a.id]),
            removeAnnotation: (a) => calls.push(["remove", a.id]),
        }));
        const ctx = {
            $refs: {},
            textAnnoFormatter: jest.fn(),
            getAPITextAnnotationBody: () => ({}),
            createTextAnnotation: async () => ({ pk: 7 }),
            shownAnnotations: new Set(),
            finishTaxonomy: jest.fn(),
        };
        methods.initAnnotations.call(ctx);
        await handlers.createAnnotation({ id: "#temporary", target: { selector: [] } });
        expect(calls).toEqual([["remove", "#temporary"], ["add", 7]]);
        expect(ctx.shownAnnotations.has(7)).toBe(true);
        // new UI: the ontology switches off after its annotation
        expect(ctx.finishTaxonomy).toHaveBeenCalledTimes(1);
    });

    it("uses the order of the lines in the panel for the positions", async () => {
        // line 3 was joined from two lines and is not at its place yet
        document.body.innerHTML =
            '<div data-line-pk="1">first</div><div data-line-pk="2">second</div>' +
            '<div data-line-pk="3">joined line</div>';
        const added = [];
        const ctx = {
            $refs: { diplomaticLines: document.body },
            legacyModeEnabled: false,
            annotationTaxonomies: { text: [] },
            // the server already has line 3 before line 2
            fetchTextAnnotations: async () => [{
                pk: 7, start_line: 3, start_offset: 7, end_line: 3, end_offset: 99,
                as_w3c: { target: { selector: { start: 12, end: 16 } } },
            }],
            anno: { addAnnotation: (a) => added.push(a), getAnnotations: () => added },
            removeEmptyHighlights: jest.fn(),
            getTextPosition: methods.getTextPosition,
            getAPIAnnotationBody: () => ({}),
        };
        await methods.loadAnnotations.call(ctx);
        expect(added[0].target.selector).toEqual(
            { type: "TextPositionSelector", start: 18, end: 22 },
        );
        expect(methods.getAPITextAnnotationBody.call(ctx, {}, { start: 18, end: 22 })).toEqual(
            { start_line: 3, start_offset: 7, end_line: 3, end_offset: 11 },
        );
    });

    it("saves the whole range of an annotation which contains another one", () => {
        document.body.innerHTML =
            '<div><span class="r6o-annotation" data-id="1">The ' +
            '<span class="r6o-annotation" data-id="2">quick</span> fox</span> runs</div>';
        const anno = { id: 1, target: { selector: { start: 1, end: 2 } } };
        const ctx = {
            $refs: { contentContainer: document.body.firstChild },
            anno: { getAnnotations: () => [anno] },
            getAPITextAnnotationBody: (_anno, { start, end }) => ({ start, end }),
            shownAnnotations: new Set([1]),
        };
        expect(methods.recalculateAnnotationSelectors.call(ctx)).toEqual([
            { id: 1, start: 0, end: 13 },
        ]);
    });

    it("saves the new positions even if the page was changed before the response", async () => {
        let respond;
        let moved = [{ id: 1, part: 3 }];
        const ctx = {
            $refs: { saveNotif: document.createElement("div") },
            updatedLines: [{ pk: 1 }],
            addToList: jest.fn(),
            removeEmptyHighlights: jest.fn(),
            recalculateAnnotationSelectors: () => moved,
            bulkUpdate: () => new Promise((resolve) => (respond = resolve)),
            bulkCreate: jest.fn(),
            allTextAnnotations: [],
            updateTextAnnotation: jest.fn(),
        };
        methods.save.call(ctx);
        moved = []; // the next page has no annotations
        expect(ctx.updateTextAnnotation).not.toHaveBeenCalled();
        respond(true);
        await new Promise((resolve) => setTimeout(resolve));
        expect(ctx.updateTextAnnotation.mock.calls[0][0]).toEqual({ id: 1, part: 3 });
    });

    it("does not save the new positions if the text could not be saved", async () => {
        const ctx = {
            $refs: { saveNotif: document.createElement("div") },
            updatedLines: [{ pk: 1 }],
            addToList: jest.fn(),
            removeEmptyHighlights: jest.fn(),
            recalculateAnnotationSelectors: () => [{ id: 1 }],
            bulkUpdate: methods.bulkUpdate,
            bulkCreate: jest.fn(),
            allTextAnnotations: [],
            updateTextAnnotation: jest.fn(),
            shownAnnotations: new Set([1]),
            $store: { dispatch: jest.fn().mockResolvedValue(false) },
        };
        methods.save.call(ctx);
        await new Promise((resolve) => setTimeout(resolve));
        expect(ctx.$store.dispatch).toHaveBeenCalledWith("transcriptions/bulkUpdate", {
            lines: [{ pk: 1 }],
            keepAnnotations: [1],
        });
        expect(ctx.updateTextAnnotation).not.toHaveBeenCalled();
    });

    it("saves, then reloads the annotations after an edit in the line dialog", async () => {
        let afterAction;
        const calls = [];
        const ctx = {
            $store: { subscribeAction: ({ after }) => (afterAction = after) },
            save: async () => calls.push("save"),
            loadAnnotations: async () => calls.push("load"),
            reloadAnnotations: () => methods.reloadAnnotations.call(ctx),
        };
        DiploPanel.created.call(ctx);
        afterAction({ type: "lines/bulkUpdate" });
        await new Promise((resolve) => setTimeout(resolve));
        expect(calls).toEqual([]);
        afterAction({ type: "transcriptions/updateContent" });
        await new Promise((resolve) => setTimeout(resolve));
        expect(calls).toEqual(["save", "load"]);
        afterAction({ type: "lines/merge" });
        afterAction({ type: "lines/bulkDelete" });
        await new Promise((resolve) => setTimeout(resolve));
        expect(calls.length).toBe(6);
    });

    it("removes the empty highlight at the end of the previous line", () => {
        const contentContainer = document.createElement("div");
        contentContainer.innerHTML =
            '<div>one<span class="r6o-annotation" data-id="1"></span></div>' +
            '<div><span class="r6o-annotation" data-id="1">two</span></div>';
        methods.removeEmptyHighlights.call({ $refs: { contentContainer } });
        expect(contentContainer.querySelectorAll(".r6o-annotation")).toHaveLength(1);
        expect(contentContainer.textContent).toBe("onetwo");
    });
});
