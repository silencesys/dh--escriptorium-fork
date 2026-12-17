import { mount } from "@vue/test-utils";
import SearchInput from "../../../vue/components/SearchInput/SearchInput.vue";

describe("SearchInput", () => {
    it("names the field by its label, or else its placeholder", () => {
        const labelled = mount(SearchInput, {
            propsData: { label: "Document name", placeholder: "Search" },
        });
        expect(labelled.find("input").attributes("aria-label")).toBe("Document name");
        const plain = mount(SearchInput, { propsData: { placeholder: "Search projects..." } });
        expect(plain.find("input").attributes("aria-label")).toBe("Search projects...");
    });

    it("shows the clear button only with text, and clears on click", async () => {
        const onClear = jest.fn();
        const wrapper = mount(SearchInput, { propsData: { value: "", onClear } });
        expect(wrapper.find(".escr-search-input-clear").exists()).toBe(false);
        await wrapper.setProps({ value: "abc" });
        await wrapper.find(".escr-search-input-clear").trigger("click");
        expect(onClear).toHaveBeenCalled();
    });
});
