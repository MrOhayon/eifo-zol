// SectionHeader.swift — title for a content section, with optional subtitle and trailing action.
//
// PUBLIC API
//   SectionHeader(_ title: String, subtitle: String? = nil,
//                 actionTitle: String? = nil, action: (() -> Void)? = nil)
//
//   Examples:
//     SectionHeader("מחירים בסניפים", subtitle: "37 סניפים ברדיוס 10 ק״מ")
//     SectionHeader("היסטוריית מחיר", actionTitle: "הכול") { showHistory = true }
//
// The title carries the VoiceOver header trait; the action is a 44pt text button.

import SwiftUI

struct SectionHeader: View {
    private let title: String
    private let subtitle: String?
    private let actionTitle: String?
    private let action: (() -> Void)?

    init(_ title: String, subtitle: String? = nil, actionTitle: String? = nil, action: (() -> Void)? = nil) {
        self.title = title
        self.subtitle = subtitle
        self.actionTitle = actionTitle
        self.action = action
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.m) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text(title)
                    .font(Theme.Typography.title2)
                    .foregroundStyle(Theme.Colors.ink)
                    .accessibilityAddTraits(.isHeader)
                if let subtitle, !subtitle.isEmpty {
                    Text(subtitle)
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)

            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .font(Theme.Typography.bodyEmphasis)
                    .foregroundStyle(Theme.Colors.ink)
                    .underline()
                    .frame(minWidth: Theme.Metrics.minHitTarget, minHeight: Theme.Metrics.minHitTarget)
                    .contentShape(Rectangle())
            }
        }
    }
}

// MARK: - Preview

#Preview("Section header") {
    VStack(spacing: Theme.Spacing.l) {
        SectionHeader("מחירים בסניפים", subtitle: "37 סניפים ברדיוס 10 ק״מ")
        SectionHeader("היסטוריית מחיר", actionTitle: "הכול") {}
    }
    .padding(Theme.Spacing.screen)
    .themeScreenBackground()
    .themeHebrewPreview()
}
