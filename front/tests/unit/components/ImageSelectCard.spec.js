import { createLocalVue, mount } from "@vue/test-utils";
import Vuex, { Store } from "vuex";
import BrowserImageGrid from "../../../vue/components/EscriptoriumBrowser/BrowserImageGrid.vue";

const localVue = createLocalVue();
localVue.use(Vuex);

const long = "AM_343_a_4to_a_very_long_file_name_of_a_folio_012r.jpg";
const pages = [
    { pk: 1, order: 0, name: "", filename: long },
    { pk: 2, order: 1, name: "Folio 12v", filename: "012v.jpg" },
];
const transcriptions = [{ pk: 5, name: "manual" }, { pk: 6, name: "ocr" }];

function images(list) {
    const store = new Store({
        modules: {
            collection: {
                namespaced: true,
                state: {
                    currentCollection: { items: [{ document_part: 2, transcription_layer: 6 }] },
                },
            },
        },
    });
    return mount(BrowserImageGrid, {
        localVue,
        store,
        propsData: { document: { transcriptions }, pages, checkSelected: (pk) => pk === 2, list },
    });
}

describe("the images to train on, as a list", () => {
    it("names each image in full, with its file's name if it has another", () => {
        const names = images(true).findAll(".filename").wrappers.map((w) => w.text());
        expect(names[0]).toBe(long);
        expect(names[1]).toMatch(/^Folio 12v\s+012v\.jpg$/);
    });

    it("selects and picks a transcription as the cards do", async () => {
        for (const list of [true, false]) {
            const wrapper = images(list);
            const cards = wrapper.findAll(".escr-image-card");
            await cards.at(0).trigger("click");
            await cards.at(0).find("label").trigger("click");
            expect(wrapper.emitted("toggle-page")).toEqual([[pages[0]], [pages[0]]]);

            const selects = wrapper.findAll(".escr-card-transcription-select select");
            expect(selects.at(0).element.disabled).toBe(true);
            expect(selects.at(1).element.value).toBe("6");
            await selects.at(1).setValue("5");
            expect(wrapper.emitted("update-transcription")).toEqual([[pages[1], "5"]]);
        }
    });

    it("is only for the list: cards keep their layout", () => {
        expect(images(true).findAll(".escr-image-select-row").length).toBe(2);
        expect(images(false).findAll(".escr-image-select-row").length).toBe(0);
        expect(images(false).find(".original-filename").exists()).toBe(false);
    });
});
