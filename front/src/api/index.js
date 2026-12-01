import axios from "axios";
import installSameOriginLinks from "../../custom/sameOriginLinks";

axios.defaults.baseURL = "/api";
axios.defaults.xsrfCookieName = "csrftoken";
axios.defaults.xsrfHeaderName = "X-CSRFToken";
axios.defaults.withCredentials = true;
// API links (e.g. the next page) are followed on the page's own origin
installSameOriginLinks(axios);

export * from "./collection";
export * from "./document";
export * from "./documentPart";
export * from "./fonts";
export * from "./project";
export * from "./scripts";
export * from "./user";
