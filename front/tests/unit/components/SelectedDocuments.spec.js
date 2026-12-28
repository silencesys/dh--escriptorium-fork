import { createLocalVue, mount } from "@vue/test-utils";
import Vuex, { Store } from "vuex";
import SelectedDocuments from "../../../vue/components/EscriptoriumBrowser/SelectedDocuments.vue";

const localVue = createLocalVue();
localVue.use(Vuex);

const item = (pk, doc) => ({
    document_part: pk, document_id: doc, document_name: `Document ${doc}`,
    part_name: `${pk}.jpg`, part_order: pk, transcription_layer: 5,
});
const settled = () => new Promise((resolve) => setTimeout(resolve));

// each document's transcriptions arrive once its `arrive[id]()` is called
function selection(arrive = null) {
    const store = new Store({
        modules: {
            project: { namespaced: true, state: { documents: [] } },
            collection: {
                namespaced: true,
                state: {
                    currentCollection: { items: [item(1, 10), item(2, 20), item(3, 20)] },
                    documentTranscriptions: {},
                },
                mutations: {
                    remove(state, pk) {
                        state.currentCollection.items = state.currentCollection.items
                            .filter((i) => i.document_part !== pk);
                    },
                },
                actions: {
                    removeItem: ({ commit }, pk) => commit("remove", pk),
                    updateItemTranscription: () => {},
                    fetchDocumentTranscriptions: (_, id) => arrive && new Promise((resolve) => {
                        arrive[id] = resolve;
                    }),
                },
            },
        },
    });
    return mount(SelectedDocuments, { localVue, store });
}

const open = (wrapper) => wrapper.findAll(".escr-doc-expand.active").wrappers
    .map((w) => w.find(".escr-doc-expand-name").text());

describe("a collection's selected images", () => {
    it("shows the first document's at once", async () => {
        const wrapper = selection();
        expect(wrapper.find(".escr-folder-empty").exists()).toBe(false);
        await settled();
        expect(open(wrapper)).toEqual(["Document 10"]);
        expect(wrapper.find(".escr-folder-empty").exists()).toBe(false);
    });

    it("still closes a document on a click", async () => {
        const wrapper = selection();
        await settled();
        await wrapper.find(".escr-doc-expand").trigger("click");
        expect(open(wrapper)).toEqual([]);
        expect(wrapper.find(".escr-folder-empty").exists()).toBe(true);
    });

    it("moves on when the open document has no images left", async () => {
        const wrapper = selection();
        await settled();
        await wrapper.find(".escr-remove-part-btn").trigger("click");
        await settled();
        expect(open(wrapper)).toEqual(["Document 20"]);
    });

    it("keeps the document picked while the first one loads", async () => {
        const arrive = {};
        const wrapper = selection(arrive);
        await wrapper.findAll(".escr-doc-expand").at(1).trigger("click");
        arrive[20]();
        await settled();
        arrive[10]();
        await settled();
        expect(open(wrapper)).toEqual(["Document 20"]);
    });
});
