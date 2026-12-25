import mountPage from "./mountPage";
import store from "../store";
import OntologyOverview from "../pages/OntologyOverview/OntologyOverview.vue";

export default mountPage({
    el: "#ontology-overview-page",
    store,
    components: {
        "ontology-overview-page": OntologyOverview,
    },
});
