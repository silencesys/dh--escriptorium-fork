import ImageCard from "../../../vue/components/ImageCard/ImageCard.vue";
import Table from "../../../vue/components/Table/Table.vue";

const target = (selector) => ({ closest: (s) => s.split(", ").includes(selector) || null });

describe("ImageCard shift-click", () => {
    const { onImageClick } = ImageCard.methods;
    const ctx = () => ({ part: { pk: "7", order: 2 }, onToggleSelected: jest.fn() });

    it("selects the image when shift is held", () => {
        const c = ctx();
        const e = { shiftKey: true };
        onImageClick.call(c, e);
        expect(c.onToggleSelected).toHaveBeenCalledWith(e, 7, 3);
    });

    it("opens the image on a plain click", () => {
        const c = ctx();
        onImageClick.call(c, { shiftKey: false });
        expect(c.onToggleSelected).not.toHaveBeenCalled();
    });
});

describe("Table shift-click", () => {
    const { handleRowClick } = Table.methods;
    const ctx = (selectable) => ({
        selectable, itemKey: "pk", onToggleSelected: jest.fn(), onRowClick: jest.fn(),
    });

    it("selects the row instead of following its link", () => {
        const c = ctx(true);
        const e = { shiftKey: true, target: target("a") };
        handleRowClick.call(c, e, { pk: "5" }, 1);
        expect(c.onToggleSelected).toHaveBeenCalledWith(e, 5, 2);
        expect(c.onRowClick).not.toHaveBeenCalled();
    });

    it("leaves the checkbox and tables without selection alone", () => {
        const row = { pk: "5" };
        const onCheckbox = ctx(true);
        handleRowClick.call(onCheckbox, { shiftKey: true, target: target("input") }, row, 1);
        expect(onCheckbox.onToggleSelected).not.toHaveBeenCalled();

        const notSelectable = ctx(false);
        handleRowClick.call(notSelectable, { shiftKey: true, target: target("td") }, row, 1);
        expect(notSelectable.onToggleSelected).not.toHaveBeenCalled();
    });
});
