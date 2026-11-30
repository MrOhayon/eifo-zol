import Accessibility
import SwiftData
import SwiftUI

/// Product screen (contracts §6): header, store prices cheapest first (separate club price
/// rows, promotions), "בסניף"/"באתר" tabs when both channels exist, favorite with target price,
/// add-to-list menu and the 12-month chart with the yearly minimum.
///
/// Push it inside the host tab's `NavigationStack`; it has no stack of its own.
struct ProductDetailView: View {
    let barcode: String
    private let placeholderName: String?

    init(barcode: String, placeholderName: String? = nil) {
        self.barcode = barcode
        let trimmed = placeholderName?.trimmingCharacters(in: .whitespacesAndNewlines)
        self.placeholderName = (trimmed?.isEmpty ?? true) ? nil : trimmed
    }

    @Environment(AppSettings.self) private var settings
    @Environment(LocationService.self) private var location
    @Environment(AppNavigation.self) private var navigation
    @Environment(\.apiClient) private var api
    @Environment(\.modelContext) private var modelContext
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @State private var model = ProductDetailModel()
    @State private var channel: StoreChannel = .store
    @State private var showsAllStores = false
    @State private var showsTargetSheet = false
    @State private var showsNewListAlert = false
    @State private var newListName = ""

    /// Store rows shown before "show all".
    private static let collapsedStoreCount = 12

    var body: some View {
        content
            .navigationTitle(navigationTitleText)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { toolbarContent }
            .task(id: loadKey) {
                await load(force: false)
            }
            .task {
                // Cached state only; the server refresh runs in load(force:) once the
                // location filter is resolved, so the cached below-target flags (tab badge)
                // are computed for the same place as the Favorites tab.
                model.showCachedFavorite(barcode: barcode, context: modelContext)
                await model.loadLists(api: api)
            }
            .task(id: model.banner?.id) {
                guard let id = model.banner?.id else { return }
                try? await Task.sleep(for: .seconds(3.5))
                if !Task.isCancelled {
                    model.dismissBanner(id: id)
                }
            }
            .onChange(of: model.banner?.id) { _, newID in
                if newID != nil, let message = model.banner?.message {
                    AccessibilityNotification.Announcement(message).post()
                }
            }
            .sheet(isPresented: $showsTargetSheet) {
                targetSheet
            }
            .alert("רשימה חדשה", isPresented: $showsNewListAlert) {
                TextField("שם הרשימה", text: $newListName)
                Button("יצירה והוספה") {
                    let name = newListName
                    Task { await model.createList(named: name, adding: barcode, api: api) }
                }
                Button("ביטול", role: .cancel) {}
            } message: {
                Text("המוצר יתווסף לרשימה החדשה.")
            }
            .alert("לא הצלחנו", isPresented: errorAlertBinding) {
                Button("אישור", role: .cancel) {}
            } message: {
                Text(model.alertMessage ?? "")
            }
            .overlay(alignment: .bottom) {
                bannerView
            }
            .animation(reduceMotion ? nil : .easeInOut(duration: 0.25), value: model.banner)
            .sensoryFeedback(.success, trigger: model.banner?.id) { _, newID in
                newID != nil
            }
            .themeScreenBackground()
    }

    // MARK: - Content

    @ViewBuilder
    private var content: some View {
        switch model.phase {
        case .loading:
            LoadingView(style: .detail)
        case .notFound:
            EmptyStateView(
                systemImage: "barcode.viewfinder",
                title: "המוצר לא נמצא",
                message: "אין לנו מידע על הקוד \(ProductCodeFormatting.visibleCode(barcode)). ייתכן שהרשתות עוד לא פרסמו אותו."
            )
        case .failed(let error):
            ErrorStateView(error: error) {
                await load(force: true)
            }
        case .loaded(let detail):
            loadedContent(detail)
        }
    }

    private func loadedContent(_ detail: ProductDetail) -> some View {
        let prices = visiblePrices(detail)
        return ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                header(detail.product)

                actionRow

                if detail.hasBothChannels {
                    SegmentedChannelPicker(
                        selection: $channel,
                        counts: [.store: detail.storePrices.count, .online: detail.onlinePrices.count]
                    )
                }

                if let best = prices.first {
                    bestPriceCard(best: best, prices: prices, detail: detail)
                    storesSection(prices: prices, product: detail.product)
                } else {
                    noPricesCard
                }

                favoriteCard(detail: detail)

                historySection(detail: detail)
            }
            .padding(.horizontal, Theme.Spacing.screen)
            .padding(.top, Theme.Spacing.l)
            .padding(.bottom, Theme.Spacing.xxl + Theme.Spacing.xl)
        }
        .refreshable {
            await load(force: true)
        }
        .onChange(of: availableChannels(detail)) { _, available in
            keepChannelAvailable(available)
        }
        .onAppear {
            keepChannelAvailable(availableChannels(detail))
        }
    }

    // MARK: Header

    private func header(_ product: Product) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.s) {
            Text(productName(product))
                .font(Theme.Typography.title2)
                .foregroundStyle(Theme.Colors.ink)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)

            if let subtitle = headerSubtitle(product) {
                Text(subtitle)
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(Theme.Colors.muted)
            }

            HStack(spacing: Theme.Spacing.s) {
                if let size = SearchResultRow.sizeText(unitQty: product.unitQty, unitType: product.unitType) {
                    StatusBadge(size, systemImage: "scalemass", tone: .neutral)
                }
                if product.isWeighted {
                    StatusBadge("נמכר במשקל", tone: .neutral)
                }
                if product.isInternalCode {
                    StatusBadge("מוצר של הרשת", tone: .outline)
                }
            }

            HStack(spacing: Theme.Spacing.xs) {
                Image(systemName: "barcode")
                    .accessibilityHidden(true)
                Text(product.isInternalCode ? "קוד פנימי של הרשת:" : "ברקוד:")
                Text(ProductCodeFormatting.visibleCode(product.barcode))
                    .monospacedDigit()
                    .textSelection(.enabled)
            }
            .font(Theme.Typography.footnote)
            .foregroundStyle(Theme.Colors.muted)
            .accessibilityElement(children: .combine)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// "תנובה · מותג: יטבתה · מוצרי חלב"
    private func headerSubtitle(_ product: Product) -> String? {
        var parts: [String] = []
        let manufacturer = product.manufacturer?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !manufacturer.isEmpty {
            parts.append(manufacturer)
        }
        if let brand = product.brand?.trimmingCharacters(in: .whitespacesAndNewlines),
           !brand.isEmpty, brand != manufacturer {
            parts.append("מותג: " + brand)
        }
        if let category = product.category?.trimmingCharacters(in: .whitespacesAndNewlines), !category.isEmpty {
            parts.append(category)
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    // MARK: Actions (list + favorite)

    private var actionRow: some View {
        HStack(spacing: Theme.Spacing.s) {
            addToListMenu {
                ProductActionChip(
                    title: "הוספה לרשימה",
                    systemImage: "cart.badge.plus",
                    isLoading: model.isAddingToList,
                    isOn: false
                )
            }
            .accessibilityLabel("הוספה לרשימת קניות")

            Button {
                toggleFavorite()
            } label: {
                ProductActionChip(
                    title: model.isFavorite ? "במועדפים" : "למועדפים",
                    systemImage: model.isFavorite ? "heart.fill" : "heart",
                    isLoading: model.isUpdatingFavorite,
                    isOn: model.isFavorite
                )
            }
            .buttonStyle(.plain)
            .disabled(model.isUpdatingFavorite)
            .accessibilityLabel(model.isFavorite ? "הסרה מהמועדפים" : "הוספה למועדפים")
        }
    }

    private func addToListMenu<MenuLabel: View>(@ViewBuilder label: () -> MenuLabel) -> some View {
        Menu {
            listMenuItems
        } label: {
            label()
        }
        .disabled(model.isAddingToList)
    }

    @ViewBuilder
    private var listMenuItems: some View {
        Section("הוספה לרשימה") {
            switch model.listsState {
            case .idle, .loading:
                Text("טוען רשימות…")
            case .failed:
                Button {
                    Task { await model.loadLists(api: api) }
                } label: {
                    Label("לא הצלחנו לטעון רשימות. נסו שוב", systemImage: "arrow.clockwise")
                }
            case .loaded:
                if model.lists.isEmpty {
                    Text("עדיין אין רשימות")
                }
                ForEach(model.lists) { list in
                    Button {
                        Task { await model.add(barcode: barcode, to: list, api: api) }
                    } label: {
                        Label(ProductDetailModel.displayName(of: list.name), systemImage: "list.bullet")
                    }
                }
            }
        }
        Button {
            newListName = ""
            showsNewListAlert = true
        } label: {
            Label("רשימה חדשה…", systemImage: "plus")
        }
    }

    @ToolbarContentBuilder
    private var toolbarContent: some ToolbarContent {
        ToolbarItem(placement: .topBarTrailing) {
            if model.detail != nil {
                Button {
                    toggleFavorite()
                } label: {
                    Label(
                        model.isFavorite ? "הסרה מהמועדפים" : "הוספה למועדפים",
                        systemImage: model.isFavorite ? "heart.fill" : "heart"
                    )
                }
                .disabled(model.isUpdatingFavorite)
            }
        }
    }

    // MARK: Best price

    private func bestPriceCard(best: StorePrice, prices: [StorePrice], detail: ProductDetail) -> some View {
        let isOnline = best.store.isOnline
        let maxPrice = prices.map(\.bestPublicPrice).max() ?? best.bestPublicPrice
        let clubStore = cheapestClubStore(prices)
        let multiBuyQty = best.bestPublicMinQty
        let cheapestSingle = cheapestSingleUnit(prices)
        let savingsText: String = "חיסכון של עד " + PriceFormatter.string(maxPrice - best.bestPublicPrice)
            + (multiBuyQty == nil ? "" : " ליחידה")
            + " לעומת החנות היקרה"
        return VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            Text(isOnline ? "הכי זול באתר" : "הכי זול בסניף")
                .font(Theme.Typography.captionEmphasis)
                .foregroundStyle(Theme.Colors.muted)

            HStack(alignment: .center, spacing: Theme.Spacing.l) {
                PriceTag(
                    price: best.bestPublicPrice,
                    originalPrice: best.price,
                    unitPrice: best.unitPrice(matching: best.bestPublicPrice),
                    unitName: best.priceUnit(productUnitType: detail.product.unitType)?.name,
                    size: .large
                )

                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    ChainBadge(chainId: best.store.chainId, name: best.store.chainName)
                    if !best.store.name.isEmpty, best.store.name != best.store.chainName {
                        Text(best.store.name)
                            .font(Theme.Typography.subheadline)
                            .foregroundStyle(Theme.Colors.ink)
                            .lineLimit(2)
                    }
                    if isOnline {
                        Text("קנייה באתר הרשת")
                            .font(Theme.Typography.footnote)
                            .foregroundStyle(Theme.Colors.muted)
                    } else if let distance = best.store.distanceText {
                        Text(distance)
                            .font(Theme.Typography.footnote.monospacedDigit())
                            .foregroundStyle(Theme.Colors.muted)
                            .accessibilityLabel("מרחק " + (best.store.distanceAccessibilityText ?? distance))
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }

            if let multiBuyQty {
                multiBuyNote(best: best, minQty: multiBuyQty)
            }

            if multiBuyQty != nil, let cheapestSingle,
               cheapestSingle.singleUnitPrice < best.singleUnitPrice {
                Label {
                    Text("יחידה אחת הכי זולה ב\(cheapestSingle.store.chainName): \(PriceFormatter.string(cheapestSingle.singleUnitPrice))")
                } icon: {
                    Image(systemName: "1.circle")
                }
                .font(Theme.Typography.footnote)
                .foregroundStyle(Theme.Colors.ink)
            }

            if prices.count > 1, maxPrice > best.bestPublicPrice {
                Label {
                    Text(savingsText)
                } icon: {
                    Image(systemName: "arrow.down.circle")
                }
                .font(Theme.Typography.footnote)
                .foregroundStyle(Theme.Colors.success)
            }

            if let clubStore, let clubPrice = clubStore.bestClubPrice, clubPrice < best.bestPublicPrice {
                HStack(alignment: .center, spacing: Theme.Spacing.s) {
                    ClubBadge()
                    Text("\(PriceFormatter.string(clubPrice)) ב\(clubStore.store.chainName)")
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.ink)
                        .lineLimit(2)
                }
                .accessibilityElement(children: .combine)
            }

            if let minRecord = yearlyMin(for: detail) {
                Label {
                    Text("מחיר המדף הזול בשנה: " + PriceFormatter.string(minRecord.price))
                } icon: {
                    Image(systemName: "chart.line.downtrend.xyaxis")
                }
                .font(Theme.Typography.footnote)
                .foregroundStyle(Theme.Colors.muted)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .themeCard()
    }

    /// The condition behind a multi-buy hero price ("2ב38" -> ₪19.00 each when buying 2):
    /// the minimum quantity, the promotion text and the price of a single unit.
    private func multiBuyNote(best: StorePrice, minQty: Decimal) -> some View {
        let description = best.bestPublicPromo?.description
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
            Label {
                Text("המחיר במבצע בקנייה של \(QuantityFormatter.string(minQty)) ומעלה")
                    .font(Theme.Typography.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.Colors.ink)
            } icon: {
                Image(systemName: "tag.fill")
                    .foregroundStyle(Theme.Colors.sale)
            }
            if !description.isEmpty {
                Text(description)
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.muted)
                    .lineLimit(2)
            }
            Text("יחידה בודדת: " + PriceFormatter.string(best.singleUnitPrice))
                .font(Theme.Typography.footnote.monospacedDigit())
                .foregroundStyle(Theme.Colors.ink)
        }
        .accessibilityElement(children: .combine)
    }

    private var noPricesCard: some View {
        VStack(spacing: Theme.Spacing.m) {
            Image(systemName: "mappin.slash")
                .font(Font.system(.title, design: .default, weight: .semibold))
                .foregroundStyle(Theme.Colors.tagInk)
                .frame(width: 64, height: 64)
                .background(Circle().fill(Theme.Colors.tag))
                .accessibilityHidden(true)
            Text("אין מחיר באזור שבחרת")
                .font(Theme.Typography.headline)
                .foregroundStyle(Theme.Colors.ink)
            Text("אף חנות ברדיוס ובערוצים שבחרתם לא מוכרת את המוצר כרגע. אפשר להגדיל את הרדיוס או להוסיף קנייה באתר.")
                .font(Theme.Typography.subheadline)
                .foregroundStyle(Theme.Colors.muted)
                .multilineTextAlignment(.center)
            Button("לשינוי האזור") {
                navigation.selectedTab = .settings
            }
            .buttonStyle(.themeSecondaryCompact)
        }
        .frame(maxWidth: .infinity)
        .themeCard()
    }

    // MARK: Stores

    private func storesSection(prices: [StorePrice], product: Product) -> some View {
        let shown = showsAllStores ? prices : Array(prices.prefix(Self.collapsedStoreCount))
        let isOnline = prices.first?.store.isOnline ?? false
        let rows = Array(shown.enumerated())
        return VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            SectionHeader(
                isOnline ? "מחירים באתרים" : "מחירים בחנויות",
                subtitle: prices.count == 1 ? "חנות אחת" : "\(prices.count) חנויות, מהזולה ליקרה"
            )

            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(rows, id: \.element.id) { index, storePrice in
                    ProductStorePriceRow(
                        storePrice: storePrice,
                        unitType: product.unitType,
                        isClubMember: settings.isClubMember(of: storePrice.store.chainId),
                        isCheapest: index == 0 && prices.count > 1
                    )
                    if index < rows.count - 1 {
                        Rectangle()
                            .fill(Theme.Colors.rule)
                            .frame(height: Theme.Metrics.hairline)
                    }
                }
            }
            .padding(.horizontal, Theme.Spacing.l)
            .background(
                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .fill(Theme.Colors.paper)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .strokeBorder(Theme.Colors.rule, lineWidth: Theme.Metrics.hairline)
            )

            if prices.count > shown.count {
                Button {
                    showsAllStores = true
                } label: {
                    ButtonLabel(title: "הצגת כל \(prices.count) החנויות", systemImage: "chevron.down")
                }
                .buttonStyle(.themeSecondary)
            }
        }
    }

    // MARK: Favorite / target price

    private func favoriteCard(detail: ProductDetail) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.s) {
                Image(systemName: model.isFavorite ? "bell.badge.fill" : "bell")
                    .foregroundStyle(Theme.Colors.ink)
                    .accessibilityHidden(true)
                Text("התראת מחיר")
                    .font(Theme.Typography.headline)
                    .foregroundStyle(Theme.Colors.ink)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 0)
                if model.isFavorite, model.belowTarget {
                    BelowTargetBadge()
                }
            }

            if model.isFavorite {
                if let target = model.targetPrice {
                    Text("נסמן את המוצר במועדפים כשמחיר המדף הזול באזור שלכם יגיע ל־\(PriceFormatter.string(target)) או פחות.")
                        .font(Theme.Typography.subheadline)
                        .foregroundStyle(Theme.Colors.muted)
                } else {
                    Text("המוצר במועדפים, בלי מחיר יעד.")
                        .font(Theme.Typography.subheadline)
                        .foregroundStyle(Theme.Colors.muted)
                }
                Button {
                    showsTargetSheet = true
                } label: {
                    ButtonLabel(
                        title: model.targetPrice == nil ? "קביעת מחיר יעד" : "עריכת מחיר היעד",
                        systemImage: "target"
                    )
                }
                .buttonStyle(.themeSecondaryCompact)
                .disabled(model.isUpdatingFavorite)
            } else {
                Text("שמרו את המוצר במועדפים עם מחיר יעד, ונסמן אותו כשהמחיר יורד.")
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(Theme.Colors.muted)
                Button {
                    showsTargetSheet = true
                } label: {
                    ButtonLabel(title: "הוספה למועדפים עם מחיר יעד", systemImage: "heart")
                }
                .buttonStyle(.themePrimary)
                .disabled(model.isUpdatingFavorite)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .themeCard()
    }

    private var targetSheet: some View {
        let detail = model.detail
        return ProductTargetPriceSheet(
            productName: detail.map { productName($0.product) } ?? navigationTitleText,
            currentPrice: detail.flatMap { cheapestListPrice(in: $0) },
            yearlyMinPrice: detail.flatMap { yearlyMin(for: $0)?.price },
            initialTarget: model.targetPrice,
            isFavorite: model.isFavorite,
            onSave: { target in
                await model.saveFavorite(barcode: barcode, target: target, api: api, context: modelContext)
            },
            onRemove: {
                await model.removeFavorite(barcode: barcode, api: api, context: modelContext)
            }
        )
    }

    // MARK: History

    private func historySection(detail: ProductDetail) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            SectionHeader("המחיר ב־12 החודשים האחרונים", subtitle: "מחיר המדף הזול ביום בכל רשת, בלי מבצעים")

            switch model.history {
            case .idle, .loading:
                SkeletonBlock(height: 230, cornerRadius: Theme.Radius.card)
                    .themeShimmer()
                    .accessibilityLabel("טוען היסטוריית מחירים")
            case .failed:
                VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                    Text("לא הצלחנו לטעון את היסטוריית המחירים.")
                        .font(Theme.Typography.subheadline)
                        .foregroundStyle(Theme.Colors.muted)
                    Button {
                        Task { await model.reloadHistory(barcode: barcode, api: api) }
                    } label: {
                        ButtonLabel(title: "נסו שוב", systemImage: "arrow.clockwise")
                    }
                    .buttonStyle(.themeSecondaryCompact)
                }
            case .loaded(let history):
                if history.series.allSatisfy({ $0.points.isEmpty }) {
                    Text("עדיין אין היסטוריית מחירים למוצר הזה.")
                        .font(Theme.Typography.subheadline)
                        .foregroundStyle(Theme.Colors.muted)
                } else {
                    ProductPriceHistoryChart(
                        series: history.series,
                        yearlyMin: history.yearlyMin ?? detail.yearlyMin
                    )
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .themeCard()
    }

    // MARK: Banner

    @ViewBuilder
    private var bannerView: some View {
        if let banner = model.banner {
            HStack(spacing: Theme.Spacing.m) {
                Image(systemName: "checkmark.circle.fill")
                    .foregroundStyle(Theme.Colors.accent)
                    .accessibilityHidden(true)
                Text(banner.message)
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(Color.white)
                    .lineLimit(2)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if let action = banner.action {
                    Button(bannerActionTitle(action)) {
                        perform(action, bannerID: banner.id)
                    }
                    .font(Theme.Typography.bodyEmphasis)
                    .foregroundStyle(Theme.Colors.accent)
                    .frame(minHeight: Theme.Metrics.minHitTarget)
                }
            }
            .padding(.horizontal, Theme.Spacing.l)
            .padding(.vertical, Theme.Spacing.s)
            .background(
                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .fill(Theme.Colors.clubFill)
            )
            .padding(.horizontal, Theme.Spacing.screen)
            .padding(.bottom, Theme.Spacing.s)
            .transition(.move(edge: .bottom).combined(with: .opacity))
            .id(banner.id)
        }
    }

    private func bannerActionTitle(_ action: ProductDetailModel.Banner.Action) -> String {
        switch action {
        case .openLists: return "לרשימות"
        case .setTarget: return "מחיר יעד"
        }
    }

    private func perform(_ action: ProductDetailModel.Banner.Action, bannerID: UUID) {
        model.dismissBanner(id: bannerID)
        switch action {
        case .openLists:
            navigation.selectedTab = .lists
        case .setTarget:
            showsTargetSheet = true
        }
    }

    // MARK: - Loading

    private var loadKey: ProductLoadKey {
        ProductLoadKey(
            barcode: barcode,
            locationMode: settings.locationMode,
            cityName: settings.cityName,
            radiusKm: settings.radiusKm,
            channels: settings.orderedChannels,
            clubChains: settings.clubChainIDs
        )
    }

    private func load(force: Bool) async {
        let key = loadKey
        let coordinate: Coordinate?
        if settings.locationMode == .gps {
            coordinate = await location.currentLocationIfAvailable()
        } else {
            coordinate = nil
        }
        if Task.isCancelled { return }
        let query = settings.locationQuery(currentLocation: coordinate)
        await model.load(key: key, location: query, api: api, force: force)
        if let detail = model.detail {
            keepChannelAvailable(availableChannels(detail))
        }
        if Task.isCancelled { return }
        await model.refreshFavorites(barcode: barcode, api: api, context: modelContext)
    }

    private func toggleFavorite() {
        if model.isFavorite {
            Task { await model.removeFavorite(barcode: barcode, api: api, context: modelContext) }
        } else {
            Task { await model.saveFavorite(barcode: barcode, target: nil, api: api, context: modelContext) }
        }
    }

    private var errorAlertBinding: Binding<Bool> {
        Binding(
            get: { model.alertMessage != nil },
            set: { isPresented in
                if !isPresented { model.alertMessage = nil }
            }
        )
    }

    // MARK: - Derived values

    private var navigationTitleText: String {
        if let detail = model.detail {
            return productName(detail.product)
        }
        return placeholderName ?? "מוצר"
    }

    private func productName(_ product: Product) -> String {
        let name = product.nameHe.trimmingCharacters(in: .whitespacesAndNewlines)
        if !name.isEmpty { return name }
        return placeholderName ?? "מוצר " + ProductCodeFormatting.visibleCode(product.barcode)
    }

    /// Channels that have at least one price, in stable order.
    private func availableChannels(_ detail: ProductDetail) -> [StoreChannel] {
        var result: [StoreChannel] = []
        if !detail.storePrices.isEmpty { result.append(.store) }
        if !detail.onlinePrices.isEmpty { result.append(.online) }
        return result
    }

    private func keepChannelAvailable(_ available: [StoreChannel]) {
        guard let first = available.first, !available.contains(channel) else { return }
        channel = first
    }

    /// Prices of the selected channel (or all, when only one channel exists), cheapest first,
    /// nearer stores first on equal prices.
    private func visiblePrices(_ detail: ProductDetail) -> [StorePrice] {
        let base: [StorePrice]
        if detail.hasBothChannels {
            base = channel == .online ? detail.onlinePrices : detail.storePrices
        } else {
            base = detail.prices
        }
        return base.sorted { lhs, rhs in
            if lhs.bestPublicPrice != rhs.bestPublicPrice {
                return lhs.bestPublicPrice < rhs.bestPublicPrice
            }
            return (lhs.store.distanceKm ?? .infinity) < (rhs.store.distanceKm ?? .infinity)
        }
    }

    private func cheapestClubStore(_ prices: [StorePrice]) -> StorePrice? {
        prices
            .filter { $0.hasClubDeal && $0.bestClubPrice != nil }
            .min { ($0.bestClubPrice ?? 0) < ($1.bestClubPrice ?? 0) }
    }

    /// The store where one unit (no multi-buy, no club card) costs least.
    private func cheapestSingleUnit(_ prices: [StorePrice]) -> StorePrice? {
        prices.min { lhs, rhs in
            if lhs.singleUnitPrice != rhs.singleUnitPrice {
                return lhs.singleUnitPrice < rhs.singleUnitPrice
            }
            return (lhs.store.distanceKm ?? .infinity) < (rhs.store.distanceKm ?? .infinity)
        }
    }

    /// Lowest current shelf (list) price in the area. The favorites alert
    /// (`current_min_price` / `below_target` in GET /v1/favorites) compares the target with
    /// this list-price minimum, so the target sheet suggests the same figure.
    private func cheapestListPrice(in detail: ProductDetail) -> Decimal? {
        detail.prices.map(\.price).min()
    }

    private func yearlyMin(for detail: ProductDetail) -> YearlyMin? {
        if case .loaded(let history) = model.history, let historyMin = history.yearlyMin {
            return historyMin
        }
        return detail.yearlyMin
    }
}

/// Outlined action button content used in the product screen's action row.
private struct ProductActionChip: View {
    let title: String
    let systemImage: String
    let isLoading: Bool
    let isOn: Bool

    var body: some View {
        HStack(spacing: Theme.Spacing.s) {
            if isLoading {
                ProgressView()
                    .controlSize(.small)
                    .accessibilityHidden(true)
            } else {
                Image(systemName: systemImage)
                    .foregroundStyle(isOn ? Theme.Colors.sale : Theme.Colors.ink)
                    .accessibilityHidden(true)
            }
            Text(title)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        .font(Theme.Typography.bodyEmphasis)
        .foregroundStyle(Theme.Colors.ink)
        .frame(maxWidth: .infinity, minHeight: Theme.Metrics.minHitTarget)
        .padding(.horizontal, Theme.Spacing.m)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                .fill(isOn ? Theme.Colors.panel : Color.clear)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                .strokeBorder(Theme.Colors.ink, lineWidth: 1.5)
        )
        .contentShape(RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous))
    }
}
