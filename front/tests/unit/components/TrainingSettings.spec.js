import { mount } from "@vue/test-utils";
import TrainingSettings from "../../../vue/components/TrainingSettings/TrainingSettings.vue";

jest.mock("../../../src/api/customTraining", () => ({
    retrieveTrainingInfo: jest.fn(() => Promise.resolve({
        data: {
            available: true,
            device: "cuda",
            choices: {
                schedule: ["constant", "cosine", "reduceonplateau"],
                optimizer_schedules: { "AdamW+Muon": ["constant", "cosine"] },
                normalization: [],
                precision: ["32", "bf16-mixed"],
            },
            remote: { available: true, precision: "bf16-mixed" },
            limits: { batch_size: 64 },
            defaults: {
                recognition: {
                    vgsl: { epochs: 50, quit: "early", lag: 10, optimizer: "AdamW" },
                    ppocrv6: { epochs: 100, quit: "early", lag: 10, optimizer: "AdamW+Muon" },
                },
                segmentation: { blla: { epochs: 50, quit: "early", lag: 10 } },
            },
        },
    })),
}));

const custom = async (modelType, fields, props = {}) => {
    const wrapper = mount(TrainingSettings, { propsData: { modelType, ...props } });
    await new Promise((resolve) => setTimeout(resolve));
    await wrapper.setData({ mode: "custom" });
    Object.assign(wrapper.vm.fields, fields);
    return wrapper.vm.options;
};

describe("TrainingSettings validation", () => {
    it("holds out whole images by default, sending nothing", async () => {
        expect(await custom("recognizer", {})).toEqual({});
    });

    it("sends the images held out and where they are taken from", async () => {
        const options = await custom("recognizer", {
            validation_pages: "10", validation_spread: "even",
        });
        expect(options).toEqual({ validation_pages: 10, validation_spread: "even" });
    });

    it("sends random lines alone, and never for segmentation", async () => {
        const fields = { validation: "lines", validation_pages: "10" };
        expect(await custom("recognizer", fields)).toEqual({ validation: "lines" });
        expect(await custom("segmenter", fields)).toEqual({ validation_pages: 10 });
    });
});

describe("TrainingSettings schedules", () => {
    it("are those the architecture's optimizer trains with", async () => {
        const wrapper = mount(TrainingSettings, { propsData: { modelType: "recognizer" } });
        await new Promise((resolve) => setTimeout(resolve));
        await wrapper.setData({ mode: "custom", fields: { schedule: "reduceonplateau" } });
        expect(wrapper.vm.options.schedule).toBe("reduceonplateau");

        // one PP-OCR can't use is dropped
        await wrapper.setData({ fields: { architecture: "ppocrv6" } });
        expect(wrapper.vm.schedules).toEqual(["constant", "cosine"]);
        expect(wrapper.vm.options).toEqual({ architecture: "ppocrv6" });

        // another optimizer brings the others back
        await wrapper.setData({ fields: { extra: "optimizer = AdamW" } });
        expect(wrapper.vm.schedules).toContain("reduceonplateau");
    });
});

describe("TrainingSettings gradient clipping", () => {
    it("sends a chosen value, 0 included, and nothing when left empty", async () => {
        expect(await custom("recognizer", { gradient_clip_val: "0.5" }))
            .toEqual({ gradient_clip_val: 0.5 });
        expect(await custom("segmenter", { gradient_clip_val: "0" }))
            .toEqual({ gradient_clip_val: 0 });
        expect(await custom("recognizer", { gradient_clip_val: "" })).toEqual({});
    });
});

describe("TrainingSettings validation collection", () => {
    const withCollections = async (modelType, fields, collections) => {
        const wrapper = mount(TrainingSettings, { propsData: { modelType, collections } });
        await new Promise((resolve) => setTimeout(resolve));
        await wrapper.setData({ mode: "custom" });
        Object.assign(wrapper.vm.fields, fields);
        return wrapper.vm.options;
    };
    const others = [{ id: 7, name: "Held out" }];

    it("validates on the picked collection, segmentation too", async () => {
        const fields = {
            validation: "collection", validation_collection: "7", validation_pages: "3",
        };
        expect(await withCollections("segmenter", fields, others))
            .toEqual({ validation: "collection", validation_collection: 7 });
    });

    it("asks the server for one when none is picked", async () => {
        expect(await withCollections("recognizer", { validation: "collection" }, others))
            .toEqual({ validation: "collection" });
    });

    it("holds out images when there is no other collection", async () => {
        expect(await withCollections("recognizer", { validation: "collection" }, []))
            .toEqual({});
    });
});

describe("TrainingSettings precision", () => {
    it("is chosen for a training on RunPod only", async () => {
        expect(await custom("recognizer", { precision: "32" }, { onGpu: true }))
            .toEqual({ precision: "32" });
        expect(await custom("recognizer", { precision: "32" })).toEqual({});
    });
});

describe("TrainingSettings learning rates", () => {
    it("say how fast they are, and their decimal", async () => {
        const wrapper = mount(TrainingSettings, { propsData: { modelType: "recognizer" } });
        expect(wrapper.vm.rateLabel("5e-4")).toBe("5e-4 (0.0005) · medium");
        expect(wrapper.vm.rateLabel("1e-2")).toBe("0.01 · very fast");
        expect(wrapper.vm.rateLabel("1e-5")).toBe("1e-5 (0.00001) · very careful");
        expect(wrapper.vm.rateLabel(undefined)).toBe("");
    });
});
