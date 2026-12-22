// imports the whole store, which needs this module
jest.mock("../../../vue/store/util/throttle", () => ({ throttle: jest.fn() }));

import imagesStore from "../../../vue/store/modules/images";

describe("images store", () => {
    // these actions of the document store show errors, but do not throw them,
    // so only the document store knows whether the selection can be cleared
    it.each([
        "handleSubmitAlign",
        "handleSubmitExport",
        "handleSubmitSegmentation",
        "confirmOverwriteWarning",
        "handleSubmitTranscribe",
    ])("%s leaves the selection to the document store", async (action) => {
        const commit = jest.fn();
        const dispatch = jest.fn(() => Promise.resolve());
        await imagesStore.actions[action]({ commit, dispatch, rootState: {} });
        expect(dispatch).toHaveBeenCalledWith(`document/${action}`, null, { root: true });
        expect(commit).not.toHaveBeenCalledWith("setSelectedParts", expect.anything());
    });
});
