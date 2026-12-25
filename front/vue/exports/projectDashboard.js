import mountPage from "./mountPage";
import store from "../store";
import Project from "../pages/Project/Project.vue";

export default mountPage({
    el: "#project-dashboard",
    store,
    components: {
        "project-dashboard": Project,
    },
});
