import UIKit

/// The box on the iPhone that asks the person whether what an agent asked for may open. One at a time: a second
/// request is turned away while a box is up, so the box never changes under the finger.
@MainActor final class ConfirmBox {
    private static var current: ConfirmBox?

    private let alert: UIAlertController
    private var answer: CheckedContinuation<ConfirmAnswer, Never>?

    static func ask(_ request: ConfirmedOpen) async -> ConfirmAnswer {
        guard current == nil else { return .busy }
        guard let front = frontController() else { return .nobody }
        let box = ConfirmBox(request)
        current = box
        defer { current = nil }
        return await box.show(on: front)
    }

    private init(_ request: ConfirmedOpen) {
        let japanese = Locale.preferredLanguages.first?.hasPrefix("ja") == true
        let title: String
        let go: String
        switch request.kind {
        case .link:
            title = japanese ? "エージェントからの頼み: 開いてよいですか" : "An agent asks to open this"
            go = japanese ? "開く" : "Open"
        case .shortcut:
            title = japanese ? "エージェントからの頼み: ショートカットを動かしてよいですか" : "An agent asks to run this shortcut"
            go = japanese ? "動かす" : "Run"
        }
        alert = UIAlertController(title: title, message: request.shown, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: japanese ? "やめる" : "Cancel", style: .cancel) { [weak self] _ in
            self?.finish(.no)
        })
        alert.addAction(UIAlertAction(title: go, style: .default) { [weak self] _ in self?.finish(.yes) })
    }

    private func show(on front: UIViewController) async -> ConfirmAnswer {
        let closing = Task { [weak self] in
            try await Task.sleep(nanoseconds: UInt64(ConfirmedOpen.boxSeconds * 1_000_000_000))
            self?.alert.dismiss(animated: true)
            self?.finish(.nobody)
        }
        defer { closing.cancel() }
        return await withCheckedContinuation { continuation in
            answer = continuation
            front.present(alert, animated: true)
        }
    }

    private func finish(_ value: ConfirmAnswer) {
        answer?.resume(returning: value)
        answer = nil
    }
}

/// Ask the person, open on a yes, and turn anything else into the error the agent reads.
@MainActor func openWhenConfirmed(_ request: ConfirmedOpen) async throws {
    if let refusal = await request.run(ask: { await ConfirmBox.ask($0) }, open: { await UIApplication.shared.open($0) }) {
        throw DeviceError(refusal)
    }
}
