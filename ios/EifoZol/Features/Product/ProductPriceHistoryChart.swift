import Charts
import SwiftUI

/// 12-month price chart: one step line per chain (daily minimum across the chain's stores),
/// a dashed red rule at the yearly minimum ("המחיר הזול בשנה") and drag-to-inspect.
///
/// The plot itself is laid out left-to-right (time runs left to right, like the price digits
/// in `PriceTag`); the legend and texts around it follow the app's RTL layout.
struct ProductPriceHistoryChart: View {
    private let series: [PriceHistorySeries]
    private let yearlyMin: YearlyMin?
    /// Unique display name per chain id (two chains with the same name get their id appended).
    private let labels: [Int: String]

    @State private var selectedDate: Date?

    init(series: [PriceHistorySeries], yearlyMin: YearlyMin?) {
        let plotted = series
            .filter { !$0.points.isEmpty }
            .map { item -> PriceHistorySeries in
                var sorted = item
                sorted.points.sort { $0.date < $1.date }
                return sorted
            }
        self.series = plotted
        self.yearlyMin = yearlyMin
        var labels: [Int: String] = [:]
        var used = Set<String>()
        for item in plotted {
            let base = item.chainName.trimmingCharacters(in: .whitespacesAndNewlines)
            var name = base.isEmpty ? "רשת \(item.chainId)" : base
            if used.contains(name) {
                name += " (\(item.chainId))"
            }
            used.insert(name)
            labels[item.chainId] = name
        }
        self.labels = labels
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            chart
                .frame(height: 230)
                .environment(\.layoutDirection, .leftToRight)
                .accessibilityLabel("גרף מחירים ב־12 החודשים האחרונים")

            legend

            if let yearlyMin {
                yearlyMinFootnote(yearlyMin)
            }
        }
    }

    // MARK: - Chart

    private var chart: some View {
        Chart {
            ForEach(series) { item in
                seriesMarks(item, name: label(for: item))
            }
            yearlyMinMarks
            selectionMarks
        }
        .chartForegroundStyleScale(domain: seriesNames, range: seriesColors)
        .chartLegend(.hidden)
        .chartXScale(domain: dateDomain)
        .chartYScale(domain: priceDomain)
        .chartXAxis {
            AxisMarks(values: .stride(by: .month, count: monthStride)) { value in
                AxisGridLine()
                AxisTick()
                AxisValueLabel {
                    if let date = value.as(Date.self) {
                        Text(DateFormatting.monthShort(date))
                    }
                }
            }
        }
        .chartYAxis {
            AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { value in
                AxisGridLine()
                AxisValueLabel {
                    if let price = value.as(Double.self) {
                        Text(Self.axisPrice(price))
                    }
                }
            }
        }
        .chartXSelection(value: $selectedDate)
    }

    @ChartContentBuilder
    private func seriesMarks(_ item: PriceHistorySeries, name: String) -> some ChartContent {
        ForEach(item.points) { point in
            LineMark(
                x: .value("תאריך", point.date),
                y: .value("מחיר", Self.double(point.minPrice)),
                series: .value("רשת", name)
            )
            .foregroundStyle(by: .value("רשת", name))
            .interpolationMethod(.stepEnd)
            .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
        }
        if item.points.count == 1, let only = item.points.first {
            // A single day draws no line; show it as a dot.
            PointMark(
                x: .value("תאריך", only.date),
                y: .value("מחיר", Self.double(only.minPrice))
            )
            .foregroundStyle(by: .value("רשת", name))
        }
    }

    @ChartContentBuilder
    private var yearlyMinMarks: some ChartContent {
        if let yearlyMin {
            RuleMark(y: .value("המחיר הזול בשנה", Self.double(yearlyMin.price)))
                .foregroundStyle(Theme.Colors.sale)
                .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [5, 4]))
                .annotation(position: .top, alignment: .leading, spacing: 2) {
                    Text("המחיר הזול בשנה " + PriceFormatter.string(yearlyMin.price))
                        .font(Theme.Typography.captionEmphasis)
                        .foregroundStyle(Theme.Colors.sale)
                        .padding(.horizontal, Theme.Spacing.xs)
                        .background(
                            RoundedRectangle(cornerRadius: Theme.Radius.tag, style: .continuous)
                                .fill(Theme.Colors.paper.opacity(0.9))
                        )
                }
        }
        if let point = yearlyMinPoint {
            PointMark(
                x: .value("תאריך", point.date),
                y: .value("מחיר", point.price)
            )
            .foregroundStyle(Theme.Colors.sale)
            .symbolSize(90)
        }
    }

    @ChartContentBuilder
    private var selectionMarks: some ChartContent {
        if let selectedDate {
            RuleMark(x: .value("תאריך", selectedDate))
                .foregroundStyle(Theme.Colors.muted.opacity(0.6))
                .lineStyle(StrokeStyle(lineWidth: 1))
        }
    }

    // MARK: - Legend (doubles as the value readout)

    private var legend: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.s) {
            Text(legendTitle)
                .font(Theme.Typography.captionEmphasis)
                .foregroundStyle(Theme.Colors.muted)

            LazyVGrid(
                columns: [GridItem(.adaptive(minimum: 140), spacing: Theme.Spacing.m, alignment: .leading)],
                alignment: .leading,
                spacing: Theme.Spacing.s
            ) {
                ForEach(series) { item in
                    legendEntry(item)
                }
            }
        }
    }

    private func legendEntry(_ item: PriceHistorySeries) -> some View {
        let price = displayedPrice(for: item)
        return HStack(spacing: Theme.Spacing.xs) {
            Circle()
                .fill(ChainBadge.color(for: item.chainId))
                .frame(width: 10, height: 10)
                .accessibilityHidden(true)
            Text(label(for: item))
                .font(Theme.Typography.footnote)
                .foregroundStyle(Theme.Colors.ink)
                .lineLimit(1)
            Spacer(minLength: Theme.Spacing.xs)
            Text(PriceFormatter.string(price))
                .font(Theme.Typography.footnote.monospacedDigit().weight(.semibold))
                .foregroundStyle(Theme.Colors.ink)
                .lineLimit(1)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(
            label(for: item) + ", "
                + (price.map { Theme.priceAccessibilityLabel($0) } ?? "אין מחיר")
        )
    }

    private var legendTitle: String {
        if let selectedDate {
            return "המחיר הזול בכל רשת ב־" + DateFormatting.day(selectedDate)
        }
        return "המחיר האחרון בכל רשת · גררו על הגרף לתאריך אחר"
    }

    private func yearlyMinFootnote(_ yearlyMin: YearlyMin) -> some View {
        var parts = ["המחיר הזול בשנה: " + PriceFormatter.string(yearlyMin.price)]
        if let chain = yearlyMin.chainName?.trimmingCharacters(in: .whitespacesAndNewlines), !chain.isEmpty {
            parts.append(chain)
        }
        if let store = yearlyMin.storeName?.trimmingCharacters(in: .whitespacesAndNewlines),
           !store.isEmpty, store != yearlyMin.chainName {
            parts.append(store)
        }
        if let observedAt = yearlyMin.observedAt {
            parts.append(DateFormatting.day(observedAt))
        }
        return HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.xs) {
            Image(systemName: "arrow.down.to.line")
                .foregroundStyle(Theme.Colors.sale)
                .accessibilityHidden(true)
            Text(parts.joined(separator: " · "))
                .font(Theme.Typography.footnote)
                .foregroundStyle(Theme.Colors.ink)
        }
        .accessibilityElement(children: .combine)
    }

    // MARK: - Data helpers

    private func label(for item: PriceHistorySeries) -> String {
        labels[item.chainId] ?? item.chainName
    }

    private var seriesNames: [String] {
        series.map { label(for: $0) }
    }

    private var seriesColors: [Color] {
        series.map { ChainBadge.color(for: $0.chainId) }
    }

    /// The price at the selected date (last known point on or before it), else the latest price.
    private func displayedPrice(for item: PriceHistorySeries) -> Decimal? {
        guard let selectedDate else { return item.points.last?.minPrice }
        return item.points.last(where: { $0.date <= selectedDate })?.minPrice
    }

    private var dateDomain: ClosedRange<Date> {
        let dates = series.flatMap { $0.points.map(\.date) }
        let start = dates.min() ?? Date()
        var end = dates.max() ?? start
        if end <= start {
            end = start.addingTimeInterval(86_400)
        }
        return start...end
    }

    private var priceDomain: ClosedRange<Double> {
        var values = series.flatMap { $0.points.map { Self.double($0.minPrice) } }
        if let yearlyMin {
            values.append(Self.double(yearlyMin.price))
        }
        let low = values.min() ?? 0
        let high = values.max() ?? 1
        let span = max(high - low, max(high * 0.1, 1))
        // Extra room on top for the yearly-minimum annotation.
        return max(0, low - span * 0.2)...(high + span * 0.25)
    }

    private var monthStride: Int {
        let days = dateDomain.upperBound.timeIntervalSince(dateDomain.lowerBound) / 86_400
        return days > 200 ? 2 : 1
    }

    private struct MinPoint {
        let date: Date
        let price: Double
    }

    private var yearlyMinPoint: MinPoint? {
        guard let yearlyMin, let observedAt = yearlyMin.observedAt, dateDomain.contains(observedAt) else {
            return nil
        }
        return MinPoint(date: observedAt, price: Self.double(yearlyMin.price))
    }

    private static func double(_ value: Decimal) -> Double {
        NSDecimalNumber(decimal: value).doubleValue
    }

    /// Axis labels: "₪12", "₪12.5", "₪12.25".
    private static func axisPrice(_ value: Double) -> String {
        let posix = Locale(identifier: "en_US_POSIX")
        if value.rounded() == value {
            return "₪" + String(format: "%.0f", locale: posix, value)
        }
        if (value * 10).rounded() == value * 10 {
            return "₪" + String(format: "%.1f", locale: posix, value)
        }
        return "₪" + String(format: "%.2f", locale: posix, value)
    }
}
