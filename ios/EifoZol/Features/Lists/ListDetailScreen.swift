import SwiftData
import SwiftUI

/// State of one shopping list: items, quantities (saved with a short debounce), add / remove, rename.
@MainActor
@Observable
final class ListDetailModel {
    let listID: String
    private(set) var name: String
    var items: [ShoppingListItem] = []
    private(set) var hasLoaded = false
    private(set) var isLoading = false
    private(set) var loadError: APIError?
    /// A failed mutation, shown in an alert.
    var alertMessage: String?
    /// Increments on every successful tap on a search result (drives haptics / feedback).
    private(set) var addCount = 0

    static let minQty: Decimal = 1
    static let maxQty: Decimal = 99
    static let saveDelay: Duration = .milliseconds(450)

    /// Latest quantity typed per barcode, not yet sent.
    @ObservationIgnored private var pendingQty: [String: Decimal] = [:]
    /// Debounce timers per barcode.
    @ObservationIgnored private var debounceTasks: [String: Task<Void, Never>] = [:]
    /// Requests already sent.
    @ObservationIgnored private var inFlightSaves: [UUID: Task<Void, Never>] = [:]
    /// Last quantity the server accepted, to revert to on failure.
    @ObservationIgnored private var confirmedQty: [String: Decimal] = [:]

    init(summary: ShoppingListSummary) {
        listID = summary.id
        name = summary.name
    }

    var summary: ShoppingListSummary {
        ShoppingListSummary(id: listID, name: name, itemsCount: items.count)
    }

    func quantity(of barcode: String) -> Decimal? {
        items.first(where: { $0.barcode == barcode })?.qty
    }

    // MARK: Loading

    func load(api: APIClient) async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            let detail = try await api.list(id: listID)
            if !detail.name.isEmpty { name = detail.name }
            confirmedQty = Dictionary(detail.items.map { ($0.barcode, $0.qty) }, uniquingKeysWith: { _, last in last })
            var fetched = detail.items
            // Quantities typed but not yet saved win over the server copy.
            for index in fetched.indices {
                if let pending = pendingQty[fetched[index].barcode] {
                    fetched[index].qty = pending
                }
            }
            items = fetched
            hasLoaded = true
            loadError = nil
        } catch {
            let apiError = APIError.wrap(error)
            guard !apiError.isCancelled else { return }
            if !hasLoaded {
                loadError = apiError
            }
        }
    }

    // MARK: Quantities

    func canIncrement(_ item: ShoppingListItem) -> Bool { item.qty < Self.maxQty }
    func canDecrement(_ item: ShoppingListItem) -> Bool { item.qty > Self.minQty }

    /// Changes the quantity on screen at once and saves it after a short pause, so fast taps send one request.
    func changeQuantity(of barcode: String, by delta: Decimal, api: APIClient) {
        guard let index = items.firstIndex(where: { $0.barcode == barcode }) else { return }
        let current = items[index].qty
        if delta > 0, current >= Self.maxQty { return }
        if delta < 0, current <= Self.minQty { return }
        let next = min(max(current + delta, Self.minQty), Self.maxQty)
        guard next != current else { return }
        items[index].qty = next
        pendingQty[barcode] = next
        scheduleSave(barcode: barcode, api: api)
    }

    private func scheduleSave(barcode: String, api: APIClient) {
        debounceTasks[barcode]?.cancel()
        debounceTasks[barcode] = Task { [weak self] in
            do {
                try await Task.sleep(for: ListDetailModel.saveDelay)
            } catch {
                return
            }
            self?.startSave(barcode: barcode, api: api)
        }
    }

    private func startSave(barcode: String, api: APIClient) {
        debounceTasks[barcode] = nil
        guard let qty = pendingQty.removeValue(forKey: barcode) else { return }
        let listID = self.listID
        let token = UUID()
        let task = Task { [weak self] in
            let failure: APIError?
            do {
                try await api.setListItem(listID: listID, barcode: barcode, qty: qty)
                failure = nil
            } catch {
                failure = APIError.wrap(error)
            }
            self?.finishSave(token: token, barcode: barcode, qty: qty, failure: failure)
        }
        inFlightSaves[token] = task
    }

    private func finishSave(token: UUID, barcode: String, qty: Decimal, failure: APIError?) {
        inFlightSaves[token] = nil
        guard let failure else {
            confirmedQty[barcode] = qty
            return
        }
        guard !failure.isCancelled else { return }
        // Revert only when the user has not typed a newer quantity meanwhile.
        if pendingQty[barcode] == nil,
           let index = items.firstIndex(where: { $0.barcode == barcode }),
           let confirmed = confirmedQty[barcode] {
            items[index].qty = confirmed
        }
        alertMessage = "לא הצלחנו לשמור את הכמות. " + failure.userMessage
    }

    /// Sends every pending quantity now and waits for all saves, so a basket sees the latest list.
    func flushPendingSaves(api: APIClient) async {
        for barcode in Array(pendingQty.keys) {
            debounceTasks[barcode]?.cancel()
            startSave(barcode: barcode, api: api)
        }
        await waitForSaves()
    }

    private func waitForSaves() async {
        for task in Array(inFlightSaves.values) {
            await task.value
        }
    }

    // MARK: Add / remove

    /// Adds a search result: new items start at 1, an item already in the list gets +1.
    func add(_ result: SearchItem, api: APIClient) async {
        if let existing = items.first(where: { $0.barcode == result.barcode }) {
            guard existing.qty < Self.maxQty else {
                alertMessage = "אפשר להוסיף עד 99 יחידות מכל מוצר."
                return
            }
            changeQuantity(of: result.barcode, by: 1, api: api)
            addCount += 1
            return
        }
        let displayName = result.nameHe.isEmpty ? result.barcode : result.nameHe
        items.append(ShoppingListItem(barcode: result.barcode, nameHe: result.nameHe, qty: 1))
        addCount += 1
        do {
            try await api.setListItem(listID: listID, barcode: result.barcode, qty: 1)
            confirmedQty[result.barcode] = 1
        } catch {
            let apiError = APIError.wrap(error)
            guard !apiError.isCancelled else { return }
            // Keep the item only if the user already changed its quantity (that save re-sends it).
            if pendingQty[result.barcode] == nil {
                items.removeAll { $0.barcode == result.barcode }
            }
            if apiError.isNotFound {
                alertMessage = "המוצר \"\(displayName)\" לא נמצא בשרת ולכן לא נוסף לרשימה."
            } else {
                alertMessage = "לא הצלחנו להוסיף את \"\(displayName)\". " + apiError.userMessage
            }
        }
    }

    /// Swipe-to-delete: removes the rows at once, then deletes them on the server.
    func remove(at offsets: IndexSet, api: APIClient) {
        let removed = offsets.sorted().compactMap { offset -> (offset: Int, item: ShoppingListItem)? in
            guard items.indices.contains(offset) else { return nil }
            return (offset, items[offset])
        }
        guard !removed.isEmpty else { return }
        items.remove(atOffsets: offsets)
        for entry in removed {
            let barcode = entry.item.barcode
            debounceTasks[barcode]?.cancel()
            debounceTasks[barcode] = nil
            pendingQty[barcode] = nil
        }
        Task { [weak self] in
            await self?.deleteOnServer(removed, api: api)
        }
    }

    func remove(barcode: String, api: APIClient) {
        guard let index = items.firstIndex(where: { $0.barcode == barcode }) else { return }
        remove(at: IndexSet(integer: index), api: api)
    }

    private func deleteOnServer(_ removed: [(offset: Int, item: ShoppingListItem)], api: APIClient) async {
        // A quantity save still on the wire must not re-create the item after the delete.
        await waitForSaves()
        var failed: [(offset: Int, item: ShoppingListItem)] = []
        var lastError: APIError?
        for entry in removed {
            do {
                try await api.removeListItem(listID: listID, barcode: entry.item.barcode)
                confirmedQty[entry.item.barcode] = nil
            } catch {
                let apiError = APIError.wrap(error)
                if apiError.isNotFound {
                    confirmedQty[entry.item.barcode] = nil
                    continue
                }
                failed.append(entry)
                lastError = apiError
            }
        }
        guard !failed.isEmpty else { return }
        for entry in failed.sorted(by: { $0.offset < $1.offset })
        where !items.contains(where: { $0.barcode == entry.item.barcode }) {
            items.insert(entry.item, at: min(entry.offset, items.count))
        }
        if let lastError, !lastError.isCancelled {
            alertMessage = "לא הצלחנו למחוק מהרשימה. " + lastError.userMessage
        }
    }

    // MARK: Rename

    func rename(to newName: String, api: APIClient) async {
        let clean = ListsTabModel.cleanName(newName)
        guard !clean.isEmpty, clean != name else { return }
        let previous = name
        name = clean
        do {
            try await api.renameList(id: listID, name: clean)
        } catch {
            let apiError = APIError.wrap(error)
            name = previous
            if !apiError.isCancelled {
                alertMessage = "לא הצלחנו לשנות את שם הרשימה. " + apiError.userMessage
            }
        }
    }
}

/// One shopping list: items with quantity steppers, add via search, "איפה הכי זול?".
struct ListDetailScreen: View {
    private let onSummaryChange: (ShoppingListSummary) -> Void
    private let onFindCheapest: (_ listID: String, _ listName: String, _ items: [ShoppingListItem]) -> Void

    @Environment(\.apiClient) private var api
    @Environment(\.modelContext) private var modelContext
    @Environment(AppSettings.self) private var settings
    @Environment(AppNavigation.self) private var navigation

    @State private var model: ListDetailModel
    @State private var isAdding = false
    @State private var isRenaming = false
    @State private var renameText = ""
    @State private var isPreparingBasket = false
    @State private var hasCachedBasket = false

    init(
        summary: ShoppingListSummary,
        onSummaryChange: @escaping (ShoppingListSummary) -> Void,
        onFindCheapest: @escaping (_ listID: String, _ listName: String, _ items: [ShoppingListItem]) -> Void
    ) {
        _model = State(initialValue: ListDetailModel(summary: summary))
        self.onSummaryChange = onSummaryChange
        self.onFindCheapest = onFindCheapest
    }

    var body: some View {
        content
            .themeScreenBackground()
            .navigationTitle(model.name.isEmpty ? "רשימה" : model.name)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItemGroup(placement: .primaryAction) {
                    Button {
                        isAdding = true
                    } label: {
                        Label("הוספת מוצרים", systemImage: "plus")
                    }
                    .disabled(!model.hasLoaded)

                    Menu {
                        Button {
                            renameText = model.name
                            isRenaming = true
                        } label: {
                            Label("שינוי שם", systemImage: "pencil")
                        }
                    } label: {
                        Label("עוד", systemImage: "ellipsis.circle")
                    }
                }
            }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                if model.hasLoaded && !model.items.isEmpty {
                    findCheapestBar
                }
            }
            .sheet(isPresented: $isAdding) {
                ListAddItemSheet(model: model)
            }
            .task {
                refreshCacheFlag()
                await model.load(api: api)
                onSummaryChange(model.summary)
            }
            .onChange(of: model.items.count) {
                onSummaryChange(model.summary)
            }
            .onChange(of: model.name) {
                onSummaryChange(model.summary)
            }
            .alert("שינוי שם הרשימה", isPresented: $isRenaming) {
                TextField("שם הרשימה", text: $renameText)
                Button("שמירה") {
                    let name = renameText
                    Task { await model.rename(to: name, api: api) }
                }
                Button("ביטול", role: .cancel) {}
            }
            .alert("שגיאה", isPresented: hasAlertBinding) {
                Button("אישור", role: .cancel) {}
            } message: {
                Text(model.alertMessage ?? "")
            }
    }

    // MARK: - Content

    @ViewBuilder
    private var content: some View {
        if !model.hasLoaded {
            if let error = model.loadError {
                VStack(spacing: Theme.Spacing.l) {
                    ErrorStateView(error: error) {
                        await model.load(api: api)
                    }
                    if hasCachedBasket {
                        Button {
                            onFindCheapest(model.listID, model.name, [])
                        } label: {
                            ButtonLabel(title: "הצגת התוצאה השמורה", systemImage: "clock.arrow.circlepath")
                        }
                        .buttonStyle(.themeSecondaryCompact)
                        .padding(.bottom, Theme.Spacing.xl)
                    }
                }
            } else {
                LoadingView(style: .list(rows: 6))
            }
        } else if model.items.isEmpty {
            EmptyStateView(
                systemImage: "cart.badge.plus",
                title: "הרשימה ריקה",
                message: "הוסיפו מוצרים מהחיפוש, ואז נמצא לכם איפה הכי זול לקנות את כולם",
                actionTitle: "הוספת מוצרים"
            ) {
                isAdding = true
            }
        } else {
            List {
                Section {
                    ForEach(model.items) { item in
                        ListItemRow(
                            item: item,
                            canDecrement: model.canDecrement(item),
                            canIncrement: model.canIncrement(item),
                            onDecrement: { model.changeQuantity(of: item.barcode, by: -1, api: api) },
                            onIncrement: { model.changeQuantity(of: item.barcode, by: 1, api: api) }
                        )
                        .contextMenu {
                            Button(role: .destructive) {
                                model.remove(barcode: item.barcode, api: api)
                            } label: {
                                Label("הסרה מהרשימה", systemImage: "trash")
                            }
                        }
                    }
                    .onDelete { offsets in
                        model.remove(at: offsets, api: api)
                    }
                } header: {
                    Text(ListsText.itemCount(model.items.count))
                } footer: {
                    Text("החליקו מוצר הצידה כדי להסיר אותו מהרשימה.")
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                }

                Section {
                    Button {
                        isAdding = true
                    } label: {
                        Label("הוספת מוצרים", systemImage: "plus.circle.fill")
                            .font(Theme.Typography.bodyEmphasis)
                    }
                    .frame(minHeight: Theme.Metrics.minHitTarget)
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .refreshable {
                await model.load(api: api)
            }
        }
    }

    private var findCheapestBar: some View {
        VStack(spacing: Theme.Spacing.s) {
            Button {
                Task { await findCheapest() }
            } label: {
                ButtonLabel(title: "איפה הכי זול?", systemImage: "cart", isLoading: isPreparingBasket)
            }
            .buttonStyle(.themePrimary)
            .disabled(isPreparingBasket)

            Button {
                navigation.selectedTab = .settings
            } label: {
                HStack(spacing: Theme.Spacing.xs) {
                    Image(systemName: settings.locationMode == .gps ? "location" : "mappin.and.ellipse")
                        .accessibilityHidden(true)
                    Text(settings.locationSummary)
                }
                .font(Theme.Typography.footnote)
                .foregroundStyle(Theme.Colors.muted)
                .frame(minHeight: Theme.Metrics.minHitTarget)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("אזור החיפוש: \(settings.locationSummary). מעבר להגדרות")
        }
        .padding(.horizontal, Theme.Spacing.screen)
        .padding(.top, Theme.Spacing.m)
        .padding(.bottom, Theme.Spacing.xs)
        .background(.bar)
    }

    // MARK: - Actions

    private func findCheapest() async {
        guard !isPreparingBasket else { return }
        isPreparingBasket = true
        await model.flushPendingSaves(api: api)
        isPreparingBasket = false
        onFindCheapest(model.listID, model.name, model.items)
    }

    private func refreshCacheFlag() {
        hasCachedBasket = CacheStore.basket(key: CacheStore.basketKey(listID: model.listID), in: modelContext) != nil
    }

    private var hasAlertBinding: Binding<Bool> {
        Binding(
            get: { model.alertMessage != nil },
            set: { if !$0 { model.alertMessage = nil } }
        )
    }
}

/// One list item: name, barcode and a 1...99 quantity stepper.
private struct ListItemRow: View {
    let item: ShoppingListItem
    let canDecrement: Bool
    let canIncrement: Bool
    let onDecrement: () -> Void
    let onIncrement: () -> Void

    var body: some View {
        HStack(spacing: Theme.Spacing.m) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text(item.nameHe.isEmpty ? item.barcode : item.nameHe)
                    .font(Theme.Typography.body)
                    .foregroundStyle(Theme.Colors.ink)
                    .lineLimit(3)
                if !item.nameHe.isEmpty {
                    Text(ListsBarcodeText.display(item.barcode))
                        .font(Theme.Typography.caption.monospacedDigit())
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)

            ListQuantityStepper(
                qty: item.qty,
                canDecrement: canDecrement,
                canIncrement: canIncrement,
                onDecrement: onDecrement,
                onIncrement: onIncrement
            )
        }
        .padding(.vertical, Theme.Spacing.xxs)
    }
}

/// Compact − qty + control. Buttons are borderless so taps don't select the List row.
private struct ListQuantityStepper: View {
    let qty: Decimal
    let canDecrement: Bool
    let canIncrement: Bool
    let onDecrement: () -> Void
    let onIncrement: () -> Void

    var body: some View {
        HStack(spacing: 0) {
            stepButton(systemImage: "minus", label: "הפחתה", enabled: canDecrement, action: onDecrement)
            Text(QuantityFormatter.string(qty))
                .font(Theme.Typography.bodyEmphasis.monospacedDigit())
                .foregroundStyle(Theme.Colors.ink)
                .frame(minWidth: 32)
                .contentTransition(.numericText())
                .animation(.snappy(duration: 0.2), value: qty)
                .accessibilityHidden(true)
            stepButton(systemImage: "plus", label: "הוספה", enabled: canIncrement, action: onIncrement)
        }
        .padding(.horizontal, Theme.Spacing.xxs)
        .background(Theme.Colors.panel, in: Capsule())
        .overlay(Capsule().strokeBorder(Theme.Colors.rule, lineWidth: Theme.Metrics.hairline))
        .sensoryFeedback(.selection, trigger: qty)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("כמות")
        .accessibilityValue(QuantityFormatter.string(qty))
        .accessibilityAdjustableAction { direction in
            switch direction {
            case .increment:
                if canIncrement { onIncrement() }
            case .decrement:
                if canDecrement { onDecrement() }
            @unknown default:
                break
            }
        }
    }

    private func stepButton(systemImage: String, label: String, enabled: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: systemImage)
                .font(.body.weight(.bold))
                .frame(width: Theme.Metrics.minHitTarget, height: Theme.Metrics.minHitTarget)
                .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
        .foregroundStyle(enabled ? Theme.Colors.ink : Theme.Colors.muted.opacity(0.5))
        .disabled(!enabled)
        .accessibilityLabel(label)
    }
}

/// Barcode display: chain-internal keys "int:<chain>:<code>" show only the chain's own code.
enum ListsBarcodeText {
    static func display(_ barcode: String) -> String {
        guard barcode.hasPrefix("int:") else { return barcode }
        let parts = barcode.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count >= 3 else { return barcode }
        return "קוד פנימי " + parts[2...].joined(separator: ":")
    }
}
