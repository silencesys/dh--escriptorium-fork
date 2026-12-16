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
        document.body.innerHTML = '<span class="r6o-annotation" data-id="1">a</span>';
        const ctx = {
            $refs: { saveNotif: document.createElement("div") },
            addToList: jest.fn(),
            bulkUpdate: () => Promise.resolve(0),
            bulkCreate: jest.fn(),
            // 1 is still there, 2 was erased, 3 could not be highlighted
            allTextAnnotations: [{ pk: 1 }, { pk: 2 }, { pk: 3 }],
            shownAnnotations: new Set([1, 2]),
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
        };
        methods.initAnnotations.call(ctx);
        await handlers.createAnnotation({ id: "#temporary", target: { selector: [] } });
        expect(calls).toEqual([["remove", "#temporary"], ["add", 7]]);
        expect(ctx.shownAnnotations.has(7)).toBe(true);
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
            updateTextAnnotation: jest.fn(),
        };
        methods.recalculateAnnotationSelectors.call(ctx);
        expect(ctx.updateTextAnnotation).toHaveBeenCalledWith({ id: 1, start: 0, end: 13 });
    });
});
