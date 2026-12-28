import TrainForm from "../../../vue/components/TrainForm/TrainForm.vue";

jest.mock("../../../src/api/customTraining", () => ({
    retrieveTrainingInfo: jest.fn(),
    trainCollectionWithOptions: jest.fn(),
}));

const remote = { max_price: 1, min_memory: 16, max_hours: 4, active: 0, per_user: 1 };

const mounted = async (info) => {
    const { retrieveTrainingInfo } = require("../../../src/api/customTraining");
    retrieveTrainingInfo.mockResolvedValue({ data: info });
    const vm = {
        ...TrainForm.data(),
        fetchRecognizeModels: jest.fn(),
        fetchSegmentModels: jest.fn(),
    };
    Object.defineProperty(vm, "remoteBusy", { get: () => TrainForm.computed.remoteBusy.call(vm) });
    await TrainForm.mounted.call(vm);
    return vm;
};

describe("TrainForm target", () => {
    it("trains on the rented GPU by default, listed first", async () => {
        const vm = await mounted({ remote: { available: true, ...remote } });
        expect(vm.target).toBe("runpod");
        const options = TrainForm.computed.targetOptions.call(vm);
        expect(options.map((o) => [o.value, o.selected]))
            .toEqual([["runpod", true], ["server", false]]);
        expect(TrainForm.computed.targetHint.call(vm)).toContain("at most 4 hours");
    });

    it("rents the cheapest GPU unless the user chooses another", async () => {
        const vm = await mounted({ remote: { available: true, ...remote } });
        const selected = () => TrainForm.computed.gpuOptions.call(vm)
            .filter((o) => o.selected).map((o) => o.value);
        expect(selected()).toEqual(["cheapest"]);
        expect(TrainForm.computed.gpuHint.call(vm))
            .toBe("The cheapest one free; 16 GB or more, up to $1 an hour.");

        TrainForm.methods.onChangeGpu.call(vm, "fastest");
        expect(selected()).toEqual(["fastest"]);
        expect(TrainForm.computed.gpuHint.call(vm)).toContain("RTX 4090");

        const { trainCollectionWithOptions } = require("../../../src/api/customTraining");
        trainCollectionWithOptions.mockResolvedValue({ data: {} });
        vm.currentCollection = { id: 3 };
        vm.$store = { dispatch: jest.fn() };
        await TrainForm.methods.submitTraining.call(vm);
        expect(trainCollectionWithOptions).toHaveBeenCalledWith(3, "recognizer",
            { options: {}, target: "runpod", gpu: "fastest" });
    });

    it("stays on this server when the user's RunPod trainings are all taken", async () => {
        const vm = await mounted({ remote: { available: true, ...remote, active: 1 } });
        expect(vm.target).toBe("server");
    });

    it("stays on this server when RunPod isn't offered", async () => {
        const vm = await mounted({ remote: { available: false } });
        expect(vm.target).toBe("server");
        expect(vm.remote).toBeNull();
    });

    it("sends untouched settings to our endpoint too, for the defaults shown", async () => {
        const vm = await mounted({ available: true, remote: { available: false } });
        const { trainCollectionWithOptions } = require("../../../src/api/customTraining");
        trainCollectionWithOptions.mockClear();
        trainCollectionWithOptions.mockResolvedValue({ data: {} });
        vm.currentCollection = { id: 3 };
        vm.$store = { dispatch: jest.fn() };
        await TrainForm.methods.submitTraining.call(vm);
        expect(trainCollectionWithOptions).toHaveBeenCalledWith(3, "recognizer", { options: {} });
    });
});
