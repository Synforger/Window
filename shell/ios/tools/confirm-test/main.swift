import Foundation

// The cases of ConfirmedOpen: what the person is shown, and that nothing opens without a yes in time. Run by run.sh.

var failures = 0
var checks = 0

func expect<T: Equatable>(_ actual: T, _ wanted: T, _ what: String) {
    checks += 1
    if actual != wanted {
        failures += 1
        print("FAIL \(what): got \(actual), wanted \(wanted)")
    }
}

/// Run one request with a person who gives `answer` after `seconds`. Returns what opened and what the agent is told.
func ask(_ request: ConfirmedOpen, _ answer: ConfirmAnswer, after seconds: Double = 1,
         opens: Bool = true) async -> (opened: [String], asked: [String], told: String?) {
    var clock = Date(timeIntervalSince1970: 0)
    var opened: [String] = []
    var asked: [String] = []
    let told = await request.run(now: { clock }, ask: { shown in
        asked.append(shown.shown)
        expect(opened, [], "nothing is open while the person is asked")
        clock.addTimeInterval(seconds)
        return answer
    }, open: { url in
        opened.append(url.absoluteString)
        return opens
    })
    return (opened, asked, told)
}

// --- what the person is shown ---
let page = ConfirmedOpen.link("https://example.com/a?b=c")!
expect(page.shown, "https://example.com/a?b=c", "a link is shown whole")
expect(ConfirmedOpen.link("https://example.com/\u{202E}moc")?.shown.contains("\u{202E}"), false,
       "a character that turns the text around is shown encoded")
expect(ConfirmedOpen.link("example"), nil, "a text with no scheme is not a link")
let plain = ConfirmedOpen.shortcut(name: "Lights off", input: nil)!
expect(plain.shown, "Lights off", "a shortcut is shown by its name")
expect(plain.url.absoluteString, "shortcuts://run-shortcut?name=Lights%20off", "and opened by its name")
let fed = ConfirmedOpen.shortcut(name: "Note", input: "milk & eggs")!
expect(fed.shown, "Note\n\nmilk & eggs", "the text handed to a shortcut is shown too")
expect(fed.url.absoluteString, "shortcuts://run-shortcut?name=Note&input=text&text=milk%20%26%20eggs",
       "and cannot add a part of its own to the address")

// --- what opens ---
let yes = await ask(page, .yes)
expect(yes.asked, [page.shown], "the person is asked once")
expect(yes.opened, [page.url.absoluteString], "a yes opens what was shown, once")
expect(yes.told, nil, "and the agent hears no error")
for answer in [ConfirmAnswer.no, .nobody, .busy] {
    let refused = await ask(page, answer)
    expect(refused.opened, [], "\(answer) opens nothing")
    expect(refused.told?.hasSuffix("nothing was opened"), true, "\(answer) tells the agent that nothing opened")
}
let late = await ask(page, .yes, after: ConfirmedOpen.boxSeconds)
expect(late.opened, [], "a yes after the box should have closed opens nothing")
expect(late.told?.contains("nobody answered"), true, "and counts as no answer")
let nothing = await ask(page, .yes, opens: false)
expect(nothing.told, "nothing on the iPhone opens \(page.url.absoluteString)", "a link no app takes is told")
expect(ConfirmedOpen.boxSeconds < ConfirmedOpen.callerWait, true, "the box closes before the agent stops waiting")

print("\(checks - failures)/\(checks) checks passed")
exit(failures == 0 ? 0 : 1)
