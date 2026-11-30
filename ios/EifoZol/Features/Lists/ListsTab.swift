import SwiftUI

/// Navigation routes of the Lists tab ("רשימה").
enum ListsRoute: Hashable {
    /// One shopping list with its items.
    case detail(ShoppingListSummary)
    /// "איפה הכי זול?" results for a list. `items` resolves names of missing barcodes.
    case basket(listID: String, listName: String, items: [ShoppingListItem])
}

/// State of the lists overview (`GET /v1/lists`, create / rename / delete).
@MainActor
@Observable
final class ListsTabModel {
    private(set) var lists: [ShoppingListSummary] = []
    private(set) var hasLoaded = false
    private(set) var isLoading = false
    private(set) var loadError: APIError?
    /// A failed create / rename / delete, shown in an alert.
    var alertMessage: String?

    static let maxNameLength = 100

    /// Trimmed and capped at the server's 100 characters.
    static func cleanName(_ raw: String) -> String {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        return String(trimmed.prefix(maxNameLength))
    }

    func load(api: APIClient) async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            lists = try await api.lists()
            hasLoaded = true
            loadError = nil
        } catch {
            let apiError = APIError.wrap(error)
            guard !apiError.isCancelled else { return }
            if !hasLoaded {
                loadError = apiError
            }
            // A failed background refresh keeps the lists already on screen.
        }
    }

    /// Creates a list and returns it (nil when the name is empty or the request failed).
    func create(name: String, api: APIClient) async -> ShoppingListSummary? {
        let clean = Self.cleanName(name)
        guard !clean.isEmpty else { return nil }
        do {
            var created = try await api.createList(name: clean)
            if created.name.isEmpty { created.name = clean }
            lists.removeAll { $0.id == created.id }
            lists.append(created)
            hasLoaded = true
            loadError = nil
            return created
        } catch {
            let apiError = APIError.wrap(error)
            if !apiError.isCancelled {
                alertMessage = "לא הצלחנו ליצור את הרשימה. " + apiError.userMessage
            }
            return nil
        }
    }

    func rename(_ list: ShoppingListSummary, to newName: String, api: APIClient) async {
        let clean = Self.cleanName(newName)
        guard !clean.isEmpty, clean != list.name,
              let index = lists.firstIndex(where: { $0.id == list.id }) else { return }
        let previous = lists[index].name
        lists[index].name = clean
        do {
            try await api.renameList(id: list.id, name: clean)
        } catch {
            let apiError = APIError.wrap(error)
            if let current = lists.firstIndex(where: { $0.id == list.id }) {
                lists[current].name = previous
            }
            if !apiError.isCancelled {
                alertMessage = "לא הצלחנו לשנות את שם הרשימה. " + apiError.userMessage
            }
        }
    }

    func delete(_ list: ShoppingListSummary, api: APIClient) async {
        guard let index = lists.firstIndex(where: { $0.id == list.id }) else { return }
        let removed = lists.remove(at: index)
        do {
            try await api.deleteList(id: list.id)
        } catch {
            let apiError = APIError.wrap(error)
            if apiError.isNotFound { return } // Already gone on the server.
            lists.insert(removed, at: min(index, lists.count))
            if !apiError.isCancelled {
                alertMessage = "לא הצלחנו למחוק את הרשימה. " + apiError.userMessage
            }
        }
    }

    /// Applies a change made inside the list screen (name, item count).
    func apply(_ summary: ShoppingListSummary) {
        if let index = lists.firstIndex(where: { $0.id == summary.id }) {
            lists[index] = summary
        }
    }
}

/// The "רשימה" tab: the user's shopping lists.
struct ListsTab: View {
    @Environment(\.apiClient) private var api

    @State private var model = ListsTabModel()
    @State private var path: [ListsRoute] = []

    @State private var isCreating = false
    @State private var newListName = ""
    @State private var renaming: ShoppingListSummary?
    @State private var renameText = ""
    @State private var pendingDelete: ShoppingListSummary?

    init() {}

    var body: some View {
        NavigationStack(path: $path) {
            content
                .themeScreenBackground()
                .navigationTitle("הרשימות שלי")
                .navigationBarTitleDisplayMode(.large)
                .toolbar {
                    ToolbarItem(placement: .primaryAction) {
                        Button {
                            startCreate()
                        } label: {
                            Label("רשימה חדשה", systemImage: "plus")
                        }
                    }
                }
                .navigationDestination(for: ListsRoute.self) { route in
                    destination(for: route)
                }
                .task {
                    // Runs on every appearance, so item counts are fresh after leaving a list.
                    await model.load(api: api)
                }
                .alert("רשימה חדשה", isPresented: $isCreating) {
                    TextField("שם הרשימה", text: $newListName)
                    Button("יצירה") {
                        let name = newListName
                        Task { await create(named: name) }
                    }
                    Button("ביטול", role: .cancel) {}
                } message: {
                    Text("למשל: קניות שבועיות")
                }
                .alert("שינוי שם הרשימה", isPresented: isRenamingBinding, presenting: renaming) { list in
                    TextField("שם הרשימה", text: $renameText)
                    Button("שמירה") {
                        let name = renameText
                        Task { await model.rename(list, to: name, api: api) }
                    }
                    Button("ביטול", role: .cancel) {}
                }
                .confirmationDialog(
                    "למחוק את הרשימה?",
                    isPresented: isDeletingBinding,
                    titleVisibility: .visible,
                    presenting: pendingDelete
                ) { list in
                    Button("מחיקת \"\(list.name)\"", role: .destructive) {
                        Task { await model.delete(list, api: api) }
                    }
                    Button("ביטול", role: .cancel) {}
                } message: { list in
                    Text(deleteMessage(for: list))
                }
                .alert("שגיאה", isPresented: hasAlertBinding) {
                    Button("אישור", role: .cancel) {}
                } message: {
                    Text(model.alertMessage ?? "")
                }
        }
    }

    // MARK: - Content

    @ViewBuilder
    private var content: some View {
        if !model.hasLoaded {
            if let error = model.loadError {
                ErrorStateView(error: error) {
                    await model.load(api: api)
                }
            } else {
                LoadingView(style: .list(rows: 5))
            }
        } else if model.lists.isEmpty {
            EmptyStateView(
                systemImage: "list.bullet.rectangle",
                title: "עדיין אין רשימות",
                message: "צרו רשימת קניות ונמצא לכם את הסופר הזול",
                actionTitle: "רשימה חדשה"
            ) {
                startCreate()
            }
        } else {
            List {
                Section {
                    ForEach(model.lists) { list in
                        NavigationLink(value: ListsRoute.detail(list)) {
                            ListsSummaryRow(list: list)
                        }
                        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                            Button(role: .destructive) {
                                pendingDelete = list
                            } label: {
                                Label("מחיקה", systemImage: "trash")
                            }
                        }
                        .swipeActions(edge: .leading, allowsFullSwipe: true) {
                            Button {
                                startRename(list)
                            } label: {
                                Label("שינוי שם", systemImage: "pencil")
                            }
                            .tint(.blue)
                        }
                        .contextMenu {
                            Button {
                                startRename(list)
                            } label: {
                                Label("שינוי שם", systemImage: "pencil")
                            }
                            Button(role: .destructive) {
                                pendingDelete = list
                            } label: {
                                Label("מחיקה", systemImage: "trash")
                            }
                        }
                    }
                } footer: {
                    Text("החליקו רשימה הצידה כדי למחוק אותה או לשנות את שמה.")
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .refreshable {
                await model.load(api: api)
            }
        }
    }

    @ViewBuilder
    private func destination(for route: ListsRoute) -> some View {
        switch route {
        case .detail(let summary):
            ListDetailScreen(
                summary: summary,
                onSummaryChange: { updated in
                    model.apply(updated)
                },
                onFindCheapest: { listID, listName, items in
                    path.append(.basket(listID: listID, listName: listName, items: items))
                }
            )
        case .basket(let listID, let listName, let items):
            BasketResultsView(listID: listID, listName: listName, items: items)
        }
    }

    // MARK: - Actions

    private func startCreate() {
        newListName = ""
        isCreating = true
    }

    private func create(named name: String) async {
        guard let created = await model.create(name: name, api: api) else { return }
        path.append(.detail(created))
    }

    private func startRename(_ list: ShoppingListSummary) {
        renameText = list.name
        renaming = list
    }

    private func deleteMessage(for list: ShoppingListSummary) -> String {
        switch list.itemsCount {
        case 0: return "הרשימה תימחק לצמיתות."
        case 1: return "הרשימה והמוצר שבה יימחקו לצמיתות."
        default: return "הרשימה ו־\(list.itemsCount) המוצרים שבה יימחקו לצמיתות."
        }
    }

    // MARK: - Bindings

    private var isRenamingBinding: Binding<Bool> {
        Binding(
            get: { renaming != nil },
            set: { if !$0 { renaming = nil } }
        )
    }

    private var isDeletingBinding: Binding<Bool> {
        Binding(
            get: { pendingDelete != nil },
            set: { if !$0 { pendingDelete = nil } }
        )
    }

    private var hasAlertBinding: Binding<Bool> {
        Binding(
            get: { model.alertMessage != nil },
            set: { if !$0 { model.alertMessage = nil } }
        )
    }
}

/// One list in the overview: name and item count.
private struct ListsSummaryRow: View {
    let list: ShoppingListSummary

    var body: some View {
        HStack(spacing: Theme.Spacing.m) {
            Image(systemName: "cart")
                .font(.body.weight(.semibold))
                .foregroundStyle(Theme.Colors.tagInk)
                .frame(width: 36, height: 36)
                .background(Theme.Colors.tag, in: RoundedRectangle(cornerRadius: Theme.Radius.chip))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text(list.name.isEmpty ? "רשימה ללא שם" : list.name)
                    .font(Theme.Typography.bodyEmphasis)
                    .foregroundStyle(Theme.Colors.ink)
                    .lineLimit(2)
                Text(ListsText.itemCount(list.itemsCount))
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(Theme.Colors.muted)
            }
            Spacer(minLength: 0)
        }
        .frame(minHeight: Theme.Metrics.minHitTarget)
        .accessibilityElement(children: .combine)
    }
}

/// Hebrew strings shared by the Lists and Basket screens.
enum ListsText {
    /// "אין מוצרים" / "מוצר אחד" / "7 מוצרים"
    static func itemCount(_ count: Int) -> String {
        switch count {
        case 0: return "אין מוצרים"
        case 1: return "מוצר אחד"
        default: return "\(count) מוצרים"
        }
    }
}
