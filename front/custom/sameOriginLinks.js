/*
 * Follow the API's own links on the page's origin.
 *
 * Paginated API answers give the next page as an absolute URL, built by
 * Django from how the request reached it. Behind a proxy that ends TLS (e.g.
 * Caddy in front of the stack's nginx, which forwards "http" as the scheme)
 * that URL starts with http:// on an https page: the browser blocks it as
 * mixed content and "Load more" fails with a network error.
 *
 * Any absolute URL on this page's host is therefore fetched on the page's own
 * scheme and port. Other hosts are left alone.
 */
const INSTALLED = Symbol("escrSameOriginLinks");

export function sameOrigin(url) {
    if (typeof url !== "string" || !/^https?:\/\//i.test(url)) return url;
    try {
        const parsed = new URL(url);
        if (parsed.hostname !== window.location.hostname) return url;
        if (parsed.origin === window.location.origin) return url;
        return `${window.location.origin}${parsed.pathname}${parsed.search}${parsed.hash}`;
    } catch (error) {
        return url;
    }
}

export default function installSameOriginLinks(axios) {
    if (axios[INSTALLED]) return;
    axios[INSTALLED] = true;
    axios.interceptors.request.use((config) => {
        config.url = sameOrigin(config.url);
        return config;
    });
}
