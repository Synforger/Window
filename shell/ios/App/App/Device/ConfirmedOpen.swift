import Foundation

/// What came back from the box that asks the person.
enum ConfirmAnswer { case yes, no, nobody, busy }

/// Something an agent asks the iPhone to open, which opens only after the person saw it and pressed to open it.
///
/// Used by the operations `app.open` and `shortcuts.run`. This file only decides, so it is tested on the Mac
/// (`task ios:confirm-test`); the box itself is `ConfirmBox`.
struct ConfirmedOpen: Equatable {
    enum Kind { case link, shortcut }

    /// How long the box waits for a press. Shorter than `callerWait`, so the agent still hears that nobody answered.
    static let boxSeconds: Double = 90
    /// How long the command on the Mac waits for the answer.
    static let callerWait: Double = 120

    let kind: Kind
    let url: URL
    /// The whole of what opens, as the person reads it in the box.
    let shown: String

    /// A link, shown as the address that opens (the encoded form, so that no character in it is invisible).
    static func link(_ text: String) -> ConfirmedOpen? {
        guard let url = URL(string: text), url.scheme != nil else { return nil }
        return ConfirmedOpen(kind: .link, url: url, shown: url.absoluteString)
    }

    /// A shortcut of the Shortcuts app, shown as its name and the text handed to it.
    static func shortcut(name: String, input: String?) -> ConfirmedOpen? {
        var link = URLComponents(string: "shortcuts://run-shortcut")
        var items = [URLQueryItem(name: "name", value: name)]
        if let input {
            items += [URLQueryItem(name: "input", value: "text"), URLQueryItem(name: "text", value: input)]
        }
        link?.queryItems = items
        guard let url = link?.url else { return nil }
        return ConfirmedOpen(kind: .shortcut, url: url, shown: input.map { "\(name)\n\n\($0)" } ?? name)
    }

    /// Ask, and open only on a yes given in time. Returns nil when it opened, else why it did not.
    ///
    /// The clock is read again after the answer: iOS stops the app in the background, and a box found there later
    /// must not open what was asked long ago.
    func run(now: () -> Date = Date.init, ask: (ConfirmedOpen) async -> ConfirmAnswer,
             open: (URL) async -> Bool) async -> String? {
        let deadline = now().addingTimeInterval(Self.boxSeconds)
        switch await ask(self) {
        case .no: return "the person declined on the iPhone; nothing was opened"
        case .busy: return "another request is waiting for an answer on the iPhone; nothing was opened"
        case .yes where now() < deadline:
            return await open(url) ? nil : "nothing on the iPhone opens \(url.absoluteString)"
        case .yes, .nobody:
            return "nobody answered on the iPhone within \(Int(Self.boxSeconds)) seconds; nothing was opened"
        }
    }
}
