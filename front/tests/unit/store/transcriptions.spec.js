jest.mock("../../../src/editor/api");

import { actions } from "../../../src/editor/store/transcriptions";
import * as api from "../../../src/editor/api";

describe("transcriptions store", () => {
    const rootState = { document: { id: 1 }, parts: { pk: 2 } };
    const lines = [{ pk: 3, content: "text", line: 4, transcription: 5 }];

    it("tells the server which annotations the caller saves itself", async () => {
        api.bulkUpdateLineTranscriptions.mockResolvedValue({});
        const saved = await actions.bulkUpdate({ rootState }, { lines, keepAnnotations: [6] });
        expect(saved).toBe(true);
        expect(api.bulkUpdateLineTranscriptions).toHaveBeenCalledWith(1, 2, {
            lines,
            keep_annotations: [6],
        });
    });

    it("reports that the lines could not be saved", async () => {
        api.bulkUpdateLineTranscriptions.mockRejectedValue(new Error());
        expect(await actions.bulkUpdate({ rootState }, { lines, keepAnnotations: [] })).toBe(false);
    });
});
