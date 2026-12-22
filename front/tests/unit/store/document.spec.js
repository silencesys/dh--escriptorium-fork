// imports the whole store, which needs this module
jest.mock("../../../vue/store/util/throttle", () => ({ throttle: jest.fn() }));

import documentStore from "../../../vue/store/modules/document";

const { actions } = documentStore;

describe("document store", () => {
    // an empty selection means all images, so it must only be cleared when
    // the task was queued: the next try would run on the whole document
    describe.each([
        ["handleSubmitAlign", "tasks/alignDocument"],
        ["handleSubmitExport", "tasks/exportDocument"],
        ["handleSubmitSegmentation", "tasks/segmentDocument"],
        ["confirmOverwriteWarning", "tasks/segmentDocument"],
        ["handleSubmitTranscribe", "tasks/transcribeDocument"],
    ])("%s", (action, task) => {
        const submit = async (queueTask) => {
            const commit = jest.fn();
            const dispatch = jest.fn((name) =>
                name === task ? queueTask() : Promise.resolve(),
            );
            const rootState = { images: { selectedParts: [2] } };
            await actions[action]({ commit, dispatch, rootState, state: { id: 1 } });
            expect(dispatch).toHaveBeenCalledWith(
                task, { documentId: 1, parts: [2] }, { root: true },
            );
            return commit;
        };
        const clearSelection = ["images/setSelectedParts", [], { root: true }];

        it("clears the selection of images", async () => {
            const commit = await submit(() => Promise.resolve());
            expect(commit).toHaveBeenCalledWith(...clearSelection);
        });

        it("keeps the selection when the task could not be queued", async () => {
            const commit = await submit(() => Promise.reject(new Error("failed")));
            expect(commit).not.toHaveBeenCalledWith(...clearSelection);
        });
    });
});
