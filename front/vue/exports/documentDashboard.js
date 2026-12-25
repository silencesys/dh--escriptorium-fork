import mountPage from "./mountPage";
import store from "../store";
import Document from "../pages/Document/Document.vue";

export default mountPage({
    el: "#document-dashboard",
    store,
    components: {
        "document-dashboard": Document,
    },
});
