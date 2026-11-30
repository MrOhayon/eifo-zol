// EmptyStateView.swift — centered empty state with an optional action.
//
// PUBLIC API
//   EmptyStateView(systemImage: String, title: String, message: String? = nil,
//                  actionTitle: String? = nil, action: (() -> Void)? = nil)
//
//   Examples:
//     EmptyStateView(systemImage: "magnifyingglass",
//                    title: "לא מצאנו מוצרים",
//                    message: "נסו שם אחר או סרקו את הברקוד")
//
//     EmptyStateView(systemImage: "list.bullet.rectangle",
//                    title: "עדיין אין רשימות",
//                    message: "צרו רשימת קניות ונמצא לכם את הסופר הזול",
//                    actionTitle: "רשימה חדשה") { showNewList = true }
//
// Fills the available space and centers itself; scrolls at large text sizes.
// The action button (if any) uses PrimaryButtonStyle, compact width.

import SwiftUI

struct EmptyStateView: View {
    private let systemImage: String
    private let title: String
    private let message: String?
    private let actionTitle: String?
    private let action: (() -> Void)?

    init(
        systemImage: String,
        title: String,
        message: String? = nil,
        actionTitle: String? = nil,
        action: (() -> Void)? = nil
    ) {
        self.systemImage = systemImage
        self.title = title
        self.message = message
        self.actionTitle = actionTitle
        self.action = action
    }

    var body: some View {
        GeometryReader { proxy in
            ScrollView {
                content
                    .frame(maxWidth: .infinity, minHeight: proxy.size.height)
            }
            .scrollBounceBehavior(.basedOnSize)
        }
    }

    private var content: some View {
        VStack(spacing: Theme.Spacing.l) {
            StateIllustration(systemImage: systemImage, tone: .tag)

            VStack(spacing: Theme.Spacing.s) {
                Text(title)
                    .font(Theme.Typography.title2)
                    .foregroundStyle(Theme.Colors.ink)
                    .accessibilityAddTraits(.isHeader)
                if let message, !message.isEmpty {
                    Text(message)
                        .font(Theme.Typography.body)
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .multilineTextAlignment(.center)
            .frame(maxWidth: 420)

            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .buttonStyle(.themePrimaryCompact)
                    .padding(.top, Theme.Spacing.xs)
            }
        }
        .padding(.horizontal, Theme.Spacing.xl)
        .padding(.vertical, Theme.Spacing.xxl)
    }
}

/// Icon on a round shelf-tag disc, shared by EmptyStateView and ErrorStateView.
struct StateIllustration: View {
    enum Tone {
        case tag
        case sale
    }

    let systemImage: String
    var tone: Tone = .tag

    @ScaledMetric(relativeTo: .largeTitle) private var discSize: CGFloat = 88

    var body: some View {
        Image(systemName: systemImage)
            .font(Font.system(.largeTitle, design: .default, weight: .semibold))
            .foregroundStyle(tone == .tag ? Theme.Colors.tagInk : Theme.Colors.sale)
            .frame(width: discSize, height: discSize)
            .background(
                Circle().fill(tone == .tag ? Theme.Colors.tag : Theme.Colors.sale.opacity(0.12))
            )
            .overlay(
                Circle().strokeBorder(
                    tone == .tag ? Theme.Colors.tagEdge : Theme.Colors.sale.opacity(0.35),
                    lineWidth: Theme.Metrics.hairline
                )
            )
            .accessibilityHidden(true)
    }
}

// MARK: - Preview

#Preview("Empty state") {
    EmptyStateView(
        systemImage: "list.bullet.rectangle",
        title: "עדיין אין רשימות",
        message: "צרו רשימת קניות ונמצא לכם את הסופר הכי זול באזור.",
        actionTitle: "רשימה חדשה"
    ) {}
    .themeScreenBackground()
    .themeHebrewPreview()
}

#Preview("Empty state, no action") {
    EmptyStateView(
        systemImage: "magnifyingglass",
        title: "לא מצאנו מוצרים",
        message: "נסו שם אחר או סרקו את הברקוד."
    )
    .themeScreenBackground()
    .themeHebrewPreview()
}
