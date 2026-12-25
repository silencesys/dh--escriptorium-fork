import mountPage from "./mountPage";
import store from "../store";
import ProjectsList from "../pages/ProjectsList/ProjectsList.vue";

export default mountPage({
    el: "#projects-list",
    store,
    components: {
        "projects-list": ProjectsList,
    },
});
