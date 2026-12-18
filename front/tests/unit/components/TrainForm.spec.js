import TrainForm from "../../../vue/components/TrainForm/TrainForm.vue";

jest.mock("../../../src/api/customTraining", () => ({
    retrieveTrainingInfo: jest.fn(),
    trainCollectionWithOptions: jest.fn(),
}));

const remote = { gpu: "A5000", gpus: ["A5000"], max_hours: 4, active: 0, per_user: 1 };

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
});
