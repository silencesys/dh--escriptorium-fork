import { mount } from "@vue/test-utils";
import TrainingSettings from "../../../vue/components/TrainingSettings/TrainingSettings.vue";

jest.mock("../../../src/api/customTraining", () => ({
    retrieveTrainingInfo: jest.fn(() => Promise.resolve({
        data: {
            available: true,
            device: "cuda",
            choices: { schedule: [], normalization: [] },
            limits: { batch_size: 64 },
            defaults: {
                recognition: { vgsl: { epochs: 50, quit: "early", lag: 10 } },
                segmentation: { blla: { epochs: 50, quit: "early", lag: 10 } },
            },
        },
    })),
}));

const custom = async (modelType, fields) => {
    const wrapper = mount(TrainingSettings, { propsData: { modelType } });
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

describe("TrainingSettings gradient clipping", () => {
    it("sends a chosen value, 0 included, and nothing when left empty", async () => {
        expect(await custom("recognizer", { gradient_clip_val: "0.5" }))
            .toEqual({ gradient_clip_val: 0.5 });
        expect(await custom("segmenter", { gradient_clip_val: "0" }))
            .toEqual({ gradient_clip_val: 0 });
        expect(await custom("recognizer", { gradient_clip_val: "" })).toEqual({});
    });
});
