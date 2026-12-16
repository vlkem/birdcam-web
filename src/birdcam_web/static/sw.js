self.addEventListener("install", () => {
    self.skipWaiting();
});

self.addEventListener("activate", (event) => {
    event.waitUntil(self.clients.claim());
});

self.addEventListener("push", (event) => {
    let data = {
        title: "Birdcam",
        body: "New visitor at the feeder!",
        icon: "/static/icon.png",
        badge: "/static/icon.png",
        url: "/?view=events",
    };

    if (event.data) {
        try {
            data = { ...data, ...event.data.json() };
        } catch {
            data.body = event.data.text();
        }
    }

    const options = {
        body: data.body,
        icon: data.icon || "/static/icon.png",
        badge: data.badge || "/static/icon.png",
        tag: "birdcam-visit",
        renotify: true,
        data: { url: data.url || "/?view=events" },
    };

    if (data.image) {
        options.image = data.image;
    }

    event.waitUntil(self.registration.showNotification(data.title, options));
});

self.addEventListener("notificationclick", (event) => {
    event.notification.close();
    const targetUrl = event.notification.data?.url || "/?view=events";

    event.waitUntil(
        self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
            for (const client of clientList) {
                if ("focus" in client) {
                    client.postMessage({ type: "OPEN_VIEW", view: "events" });
                    return client.focus();
                }
            }
            if (self.clients.openWindow) {
                return self.clients.openWindow(targetUrl);
            }
        })
    );
});
