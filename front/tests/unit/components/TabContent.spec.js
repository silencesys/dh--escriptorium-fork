import { createLocalVue, mount } from "@vue/test-utils";
import Vuex, { Store } from "vuex";

// hoisted, because the mocks are used by the imports
function mockPanel(name) {
    return {
        render: (h) => h("div", name),
        mounted: () => mockLog.push(`open ${name}`),
        destroyed: () => mockLog.push(`close ${name}`),
    };
}
jest.mock("../../../vue/components/SegPanel.vue", () => mockPanel("seg"));
jest.mock("../../../vue/components/VisuPanel.vue", () => mockPanel("visu"));
jest.mock("../../../vue/components/DiploPanel.vue", () => mockPanel("diplo"));

import TabContent from "../../../vue/components/TabContent.vue";

const mockLog = [];

describe("TabContent", () => {
    it("closes only the removed panel", async () => {
        global.WheelZoom = jest.fn(() => ({
            events: document.createElement("div"),
            targets: [],
        }));
        const localVue = createLocalVue();
        localVue.use(Vuex);
        const store = new Store({
            state: {
                document: {
                    editorPanels: ["segmentation", "visualisation", "diplomatic"],
                    visible_panels: {},
                },
                globalTools: {},
                parts: { loaded: true },
            },
        });
        const wrapper = mount(TabContent, {
            localVue,
            store,
            propsData: { legacyModeEnabled: false },
            stubs: ["EditorGlobalToolbar"],
        });
        expect(mockLog).toEqual(["open seg", "open visu", "open diplo"]);

        mockLog.length = 0;
        store.state.document.editorPanels = ["visualisation", "diplomatic"];
        await wrapper.vm.$nextTick();
        expect(mockLog).toEqual(["close seg"]);

        store.state.document.editorPanels = ["visualisation", "diplomatic", "segmentation"];
        await wrapper.vm.$nextTick();
        expect(mockLog).toEqual(["close seg", "open seg"]);

        // the panels are kept while another image is loaded
        store.state.parts.loaded = false;
        await wrapper.vm.$nextTick();
        store.state.parts.loaded = true;
        await wrapper.vm.$nextTick();
        expect(mockLog).toHaveLength(2);
        wrapper.destroy();
    });
});
