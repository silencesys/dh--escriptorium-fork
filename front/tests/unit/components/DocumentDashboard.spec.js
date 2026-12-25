// imports the whole store, which needs this module
jest.mock("../../../vue/store/util/throttle", () => ({ throttle: jest.fn() }));

import { createLocalVue, shallowMount } from "@vue/test-utils";
import Vuex, { Store } from "vuex";
import Document from "../../../vue/pages/Document/Document.vue";
import TaskDashboard from "../../../vue/pages/Document/TaskDashboard.vue";

const localVue = createLocalVue();
localVue.use(Vuex);

const range = (length) => Array.from({ length }, (_, i) => i + 1);

describe("document dashboard", () => {
    it("lists the 10 most recent images", () => {
        const parts = range(12).map((pk) => ({ pk }));
        const recent = Document.computed.recentParts.call({ parts });
        expect(recent.map((part) => part.pk)).toEqual(range(10));
    });

    it("lists the 5 most recent tasks", () => {
        const tasks = range(7).map((pk) => ({
            pk,
            method: `core.tasks.task${pk}`,
            tasks: [{ workflow_state: "Finished", count: 1, done_at: null }],
        }));
        const store = new Store({
            modules: { document: { namespaced: true, state: { tasks } } },
        });
        const wrapper = shallowMount(TaskDashboard, { localVue, store });
        const labels = wrapper.findAll(".task-label").wrappers.map((w) => w.text());
        expect(labels).toEqual(range(5).map((pk) => `Task${pk}`));
    });
});
