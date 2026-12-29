self.addEventListener("install", () => {
    self.skipWaiting();
});

self.addEventListener("activate", (event) => {
    event.waitUntil(self.clients.claim());
});

function toAbsoluteUrl(pathOrUrl) {
    try {
        return new URL(pathOrUrl, self.location.origin).href;
    } catch {
        return pathOrUrl;
    }
}

self.addEventListener("push", (event) => {
    let data = {
        title: "Birdcam",
        body: "New visitor at the feeder!",
        icon: "/static/icon.png",
        badge: "/api/push/badge.png",
        url: "/?view=events",
        event_id: null,
    };

    if (event.data) {
        try {
            data = { ...data, ...event.data.json() };
        } catch {
            data.body = event.data.text();
        }
    }

    const baseData = {
        url: data.url || "/?view=events",
        eventId: data.event_id || null,
    };
    const tag = data.tag || `birdcam-visit-${Date.now()}`;
    const iconUrl = toAbsoluteUrl(data.icon || "/static/icon.png");

    const richOptions = {
        body: data.body,
        icon: iconUrl,
        badge: toAbsoluteUrl(data.badge || "/api/push/badge.png"),
        tag,
        data: baseData,
    };

    if (data.timestamp) {
        richOptions.timestamp = data.timestamp;
    }
    if (data.image) {
        richOptions.image = toAbsoluteUrl(data.image);
    }
    if (data.action_title) {
        richOptions.actions = [{ action: "open_visit", title: data.action_title }];
    }

    event.waitUntil(
        self.registration.showNotification(data.title, richOptions).catch(() =>
            self.registration.showNotification(data.title, {
                body: data.body,
                icon: iconUrl,
                tag,
                data: baseData,
            })
        )
    );
});

self.addEventListener("notificationclick", (event) => {
    event.notification.close();

    const rawUrl = event.notification.data?.url || "/?view=events";
    const targetUrl = new URL(rawUrl, self.location.origin);
    const targetView = targetUrl.searchParams.get("view") || "events";
    const eventId =
        event.notification.data?.eventId || targetUrl.searchParams.get("event_id") || null;

    event.waitUntil(
        (async () => {
            const clientList = await self.clients.matchAll({
                type: "window",
                includeUncontrolled: true,
            });

            for (const client of clientList) {
                let clientUrl;
                try {
                    clientUrl = new URL(client.url);
                } catch {
                    continue;
                }
                if (clientUrl.origin !== self.location.origin) continue;

                try {
                    await client.focus();
                    if (!clientUrl.pathname.startsWith("/login")) {
                        client.postMessage({
                            type: "OPEN_VIEW",
                            view: targetView,
                            eventId,
                        });
                    }
                    return;
                } catch {
                    // Если фоновое окно не удалось сфокусировать, откроем новое ниже
                }
            }

            if (self.clients.openWindow) {
                await self.clients.openWindow(targetUrl.href);
            }
        })()
    );
});