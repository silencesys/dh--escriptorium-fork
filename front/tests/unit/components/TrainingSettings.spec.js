import { mount } from "@vue/test-utils";
import TrainingSettings from "../../../vue/components/TrainingSettings/TrainingSettings.vue";
import { retrieveBaseModelTraining } from "../../../src/api/customTraining";

jest.mock("../../../src/api/customTraining", () => ({
    retrieveTrainingInfo: jest.fn(() => Promise.resolve({
        data: {
            available: true,
            device: "cuda",
            choices: {
                schedule: ["constant", "cosine", "reduceonplateau"],
                optimizer_schedules: { "AdamW+Muon": ["constant", "cosine"] },
                optimizer_ignores: {
                    "AdamW+Muon": { cosine: ["cos_t_max"], constant: ["warmup"] },
                },
                normalization: [],
                precision: ["32", "bf16-mixed"],
            },
            remote: { available: true, precision: "bf16-mixed" },
            limits: { batch_size: 64 },
            defaults: {
                recognition: {
                    vgsl: { epochs: 50, quit: "early", lag: 10, optimizer: "AdamW" },
                    ppocrv6: {
                        epochs: 100, quit: "fixed", lag: 10, optimizer: "AdamW+Muon",
                        schedule: "cosine", lrate: 5e-4, batch_size: 64,
                        variants: {
                            tiny: {
                                epochs: 100, quit: "fixed", lag: 10, optimizer: "AdamW+Muon",
                                schedule: "cosine", lrate: 1e-3, batch_size: 64,
                            },
                        },
                    },
                },
                segmentation: { blla: { epochs: 50, quit: "early", lag: 10 } },
            },
        },
    })),
    retrieveBaseModelTraining: jest.fn((pk) => Promise.resolve({
        data: pk === 1
            ? {
                architectures: ["ppocrv6"],
                defaults: {
                    epochs: 100, quit: "fixed", lag: 10, optimizer: "AdamW+Muon",
                    schedule: "cosine", lrate: 5e-4, batch_size: 64,
                },
            }
            : {
                architectures: ["blla", "dfine"],
                defaults: { epochs: 50, quit: "early", lag: 10, cos_t_max: null },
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

describe("TrainingSettings defaults", () => {
    const mounted = async (props, data) => {
        const wrapper = mount(TrainingSettings, {
            propsData: { modelType: "recognizer", ...props },
        });
        await new Promise((resolve) => setTimeout(resolve));
        await wrapper.setData(data);
        return wrapper;
    };

    it("are those of the base model's architecture", async () => {
        const wrapper = await mounted({ baseModel: 1 }, { mode: "custom" });
        expect(wrapper.vm.summary)
            .toBe("PP-OCRv6 model: up to 100 epochs, in batches of 64 lines.");
        expect(wrapper.find("[aria-describedby=escr-help-batch_size]").attributes("placeholder"))
            .toBe("64");
        expect(wrapper.find("[aria-describedby=escr-help-stopEarly]").element.checked).toBe(false);
        expect(wrapper.vm.options).toEqual({});

        // no early stop nor backbone to freeze in the shorter run either
        await wrapper.setData({ mode: "faster" });
        expect(wrapper.vm.options).toEqual({ epochs: 30 });

        await wrapper.setProps({ baseModel: null });
        expect(wrapper.vm.options).toEqual({ epochs: 30, lag: 5 });
    });

    it("say so where the parts of a model have their own", async () => {
        const wrapper = await mounted({ baseModel: 2, modelType: "segmenter" }, { mode: "custom" });
        expect(wrapper.vm.summary).toContain("BLLA and D-FINE model: up to 50 epochs");
        expect(wrapper.vm.placeholder("cos_t_max")).toBe("Varies");
    });

    it("are not made up while the base model is read", async () => {
        retrieveBaseModelTraining.mockImplementationOnce(() => new Promise(() => {}));
        const wrapper = await mounted({ baseModel: 1 }, { mode: "custom" });
        expect(wrapper.vm.summary).toContain("Reading the base model");
    });

    it("follow the size picked, and only in Custom the architecture", async () => {
        const wrapper = await mounted({}, {
            mode: "custom", fields: { architecture: "ppocrv6", variant: "tiny" },
        });
        expect(wrapper.vm.defaults.lrate).toBe(1e-3);
        await wrapper.setData({ mode: "default" });
        expect(wrapper.vm.options).toEqual({});
        expect(wrapper.vm.summary).toContain("Up to 50 epochs");
    });

    it("leave out what the optimizer ignores", async () => {
        const wrapper = await mounted({}, {
            mode: "custom", fields: { architecture: "ppocrv6", cos_t_max: "20" },
        });
        expect(wrapper.vm.scheduleParams.map((p) => p.key)).toEqual(["cos_min_lr"]);
        expect(wrapper.vm.options).toEqual({ architecture: "ppocrv6" });
        await wrapper.setData({ fields: { schedule: "constant", warmup: "10" } });
        expect(wrapper.vm.options).toEqual({ architecture: "ppocrv6", schedule: "constant" });
    });

    it("keep the user's choice of stopping early", async () => {
        const wrapper = await mounted({}, { mode: "custom", fields: { stopEarly: false } });
        await wrapper.setData({ mode: "default" });
        await wrapper.setData({ mode: "custom" });
        expect(wrapper.vm.options).toEqual({ quit: "fixed" });
    });

    it("don't offer a normalization to segmentation", async () => {
        expect(await custom("segmenter", { normalization: "NFC" })).toEqual({});
    });
});
