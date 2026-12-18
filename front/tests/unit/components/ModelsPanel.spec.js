import ModelsPanel from "../../../vue/components/ModelsPanel/ModelsPanel.vue";

const { isTrained } = ModelsPanel.methods;

describe("ModelsPanel status", () => {
    it("is trained once it has a file and no training runs", () => {
        expect(isTrained({ training: false, file: "/media/models/a/m.mlmodel" })).toBe(true);
    });

    it("is not trained while training, or without a file", () => {
        expect(isTrained({ training: true, file: "/media/models/a/m.mlmodel" })).toBe(false);
        expect(isTrained({ training: false, file: null })).toBe(false);
    });
});
