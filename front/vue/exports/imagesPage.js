import mountPage from "./mountPage";
import store from "../store";
import Images from "../pages/Images/Images.vue";

export default mountPage({
    el: "#images-page",
    store,
    components: {
        "images-page": Images,
    },
});
