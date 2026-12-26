/** @odoo-module **/

import { Component, useState, onMounted, onWillUnmount } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { ListController } from "@web/views/list/list_controller";
import { FormController } from "@web/views/form/form_controller";
import { KanbanController } from "@web/views/kanban/kanban_controller";

const RELATED_VIEW_MODELS = {
    "fabric.customer": new Set(["fabric.customer", "fabric.khata.transaction"]),
    "fabric.product": new Set(["fabric.product", "fabric.product.stock.entry", "fabric.unit"]),
    "fabric.daily.sheet": new Set(["fabric.daily.sheet", "fabric.customer"]),
    "fabric.khata.transaction": new Set(["fabric.khata.transaction", "fabric.customer"]),
    "fabric.visit.note": new Set(["fabric.visit.note", "fabric.customer"]),
    "fabric.unit": new Set(["fabric.unit"]),
};

function shouldRefreshModel(viewModel, changedModel) {
    if (!changedModel || !viewModel) {
        return true;
    }
    const related = RELATED_VIEW_MODELS[viewModel];
    if (related) {
        return related.has(changedModel);
    }
    return viewModel === changedModel;
}

function registerStandardControllerRefresh(controller, { isForm = false } = {}) {
    let handler = null;

    onMounted(() => {
        handler = (ev) => {
            const detail = ev.detail || {};
            const rootEl = controller.rootRef?.el;
            if (!rootEl || !rootEl.isConnected || rootEl.closest(".modal")) {
                return;
            }
            if (!detail.manual && document.querySelector(".modal.show")) {
                return;
            }
            const rootRecord = controller.model?.root;
            if (!rootRecord) {
                return;
            }
            const isDirty = Boolean(rootRecord.isDirty || rootRecord.editedRecord);
            if (isForm && (!rootRecord.resId || isDirty)) {
                return;
            }
            if (!isForm && isDirty) {
                return;
            }
            if (detail.reason === "bus" && !shouldRefreshModel(controller.props?.resModel, detail.model)) {
                return;
            }
            detail.handled = true;
            detail.promises.push(controller.model.load());
        };
        controller.env.bus.addEventListener("FABRIC:REFRESH_VIEW", handler);
    });

    onWillUnmount(() => {
        if (handler) {
            controller.env.bus.removeEventListener("FABRIC:REFRESH_VIEW", handler);
            handler = null;
        }
    });
}

patch(ListController.prototype, {
    setup() {
        super.setup(...arguments);
        registerStandardControllerRefresh(this, { isForm: false });
    },
});

patch(FormController.prototype, {
    setup() {
        super.setup(...arguments);
        registerStandardControllerRefresh(this, { isForm: true });
    },
});

patch(KanbanController.prototype, {
    setup() {
        super.setup(...arguments);
        registerStandardControllerRefresh(this, { isForm: false });
    },
});

export const fabricRefreshService = {
    dependencies: ["action", "bus_service", "company"],
    start(env, { action, bus_service, company }) {
        let lastRefreshAt = Date.now();
        let needsFocusRefresh = false;
        let activePromise = null;
        let busDebounceTimer = null;
        let pendingBusPayload = null;

        async function refreshCurrentView(options = {}) {
            if (activePromise && !options.manual) {
                return activePromise;
            }
            const run = (async () => {
                const detail = {
                    manual: Boolean(options.manual),
                    reason: options.reason || "manual",
                    model: options.model || null,
                    companyIds: options.companyIds || [],
                    promises: [],
                    handled: false,
                };
                env.bus.trigger("FABRIC:REFRESH_VIEW", detail);
                if (detail.promises.length) {
                    await Promise.allSettled(detail.promises);
                } else if (detail.manual && !detail.handled) {
                    const controller = action.currentController;
                    if (controller) {
                        await action.restore(controller.jsId);
                    }
                }
                lastRefreshAt = Date.now();
            })();

            activePromise = run;
            try {
                await run;
            } finally {
                if (activePromise === run) {
                    activePromise = null;
                }
            }
        }

        function triggerFocusRefresh() {
            if (!needsFocusRefresh) {
                return;
            }
            if (document.visibilityState && document.visibilityState !== "visible") {
                return;
            }
            if (document.querySelector(".modal.show")) {
                return;
            }
            if (Date.now() - lastRefreshAt < 2000) {
                return;
            }
            needsFocusRefresh = false;
            refreshCurrentView({ manual: false, reason: "focus" });
        }

        function scheduleBusRefresh(payload) {
            const changedCompanyIds = payload?.company_ids || [];
            const activeCompanyIds = company?.activeCompanyIds || [];
            if (
                changedCompanyIds.length &&
                activeCompanyIds.length &&
                !changedCompanyIds.some((cid) => activeCompanyIds.includes(cid))
            ) {
                return;
            }
            if (document.querySelector(".modal.show")) {
                pendingBusPayload = payload;
                return;
            }
            pendingBusPayload = null;
            if (busDebounceTimer) {
                clearTimeout(busDebounceTimer);
            }
            busDebounceTimer = setTimeout(() => {
                busDebounceTimer = null;
                if (document.querySelector(".modal.show")) {
                    pendingBusPayload = payload;
                    return;
                }
                refreshCurrentView({
                    manual: false,
                    reason: "bus",
                    model: payload?.model || null,
                    companyIds: changedCompanyIds,
                });
            }, 650);
        }

        window.addEventListener("blur", () => {
            needsFocusRefresh = true;
        });
        window.addEventListener("focus", triggerFocusRefresh);
        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "hidden") {
                needsFocusRefresh = true;
            } else {
                triggerFocusRefresh();
            }
        });

        env.bus.addEventListener("ACTION_MANAGER:UI-UPDATED", () => {
            needsFocusRefresh = false;
            lastRefreshAt = Date.now();
            if (pendingBusPayload) {
                const payload = pendingBusPayload;
                setTimeout(() => {
                    if (!document.querySelector(".modal.show") && pendingBusPayload) {
                        scheduleBusRefresh(payload);
                    }
                }, 200);
            }
        });

        try {
            bus_service.subscribe("fabric_erp.data_changed", (payload) => {
                scheduleBusRefresh(payload || {});
            });
            bus_service.start();
        } catch (e) {
            console.warn("Fabric ERP bus sync unavailable; using manual + focus refresh.", e);
        }

        return {
            refreshCurrentView,
        };
    },
};

registry.category("services").add("fabric_refresh", fabricRefreshService);

export class FabricRefreshSystray extends Component {
    static template = "fabric_erp.RefreshSystray";
    static props = {};

    setup() {
        this.fabricRefresh = useService("fabric_refresh");
        this.state = useState({ isRefreshing: false });
    }

    async onRefreshClick(ev) {
        if (ev && ev.shiftKey) {
            window.location.reload();
            return;
        }
        if (this.state.isRefreshing) {
            return;
        }
        this.state.isRefreshing = true;
        const minSpin = new Promise((resolve) => setTimeout(resolve, 350));
        try {
            await Promise.all([
                this.fabricRefresh.refreshCurrentView({ manual: true, reason: "manual" }),
                minSpin,
            ]);
        } finally {
            this.state.isRefreshing = false;
        }
    }
}

registry.category("systray").add(
    "FabricRefreshSystray",
    { Component: FabricRefreshSystray },
    { sequence: 2 }
);
