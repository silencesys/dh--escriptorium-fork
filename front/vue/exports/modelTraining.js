import mountPage from "./mountPage";
import store from "../store";
import ModelTraining from "../pages/ModelTraining/ModelTraining.vue";

export default mountPage({
    el: "#model-training",
    store,
    components: {
        "model-training": ModelTraining,
    },
});
