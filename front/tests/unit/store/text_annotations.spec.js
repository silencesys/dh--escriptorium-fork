jest.mock("../../../src/editor/api");

import { actions, mutations } from "../../../src/editor/store/text_annotations";
import * as api from "../../../src/editor/api";

describe("text annotations store", () => {
    let state, rootState;
    const commit = (name, payload) => mutations[name](state, payload);
    const respond = (pks) => ({ data: { results: pks.map((pk) => ({ pk })), next: null } });

    beforeEach(() => {
        state = { all: [{ pk: 1 }, { pk: 2 }, { pk: 3 }] };
        rootState = {
            document: { id: 1 },
            parts: { pk: 1 },
            transcriptions: { selectedTranscription: 2 },
        };
    });

    it("forgets the annotations of the previous transcription layer", async () => {
        api.retrieveTextAnnotations.mockResolvedValue(respond([4]));
        const fetched = actions.fetch({ commit, rootState });
        expect(state.all).toEqual([]);
        await fetched;
        expect(state.all.map((a) => a.pk)).toEqual([4]);
    });

    it("ignores the response when another layer was selected in the meantime", async () => {
        api.retrieveTextAnnotations.mockImplementation(async () => {
            rootState.transcriptions.selectedTranscription = 5;
            return respond([4]);
        });
        expect(await actions.fetch({ commit, rootState })).toEqual([]);
        expect(state.all).toEqual([]);
    });

    it("updates an annotation on its own page", async () => {
        api.updateTextAnnotation.mockResolvedValue({ data: {} });
        rootState.parts.pk = 2;
        await actions.update({ rootState }, { id: 7, part: 1 });
        expect(api.updateTextAnnotation.mock.calls[0].slice(0, 3)).toEqual([1, 1, 7]);
    });

    it("forgets an annotation which the server has already deleted", async () => {
        api.deleteTextAnnotation.mockRejectedValue({ response: { status: 404 } });
        await actions.delete({ commit, rootState }, 2);
        expect(state.all.map((a) => a.pk)).toEqual([1, 3]);
    });
});
