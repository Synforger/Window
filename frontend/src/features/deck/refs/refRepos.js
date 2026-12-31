// The repositories behind Deck's reference links. `words` is what a book writes before a pull request number or a commit hash
// (`client #735`) and the repository it names, kept by a person; `repos` is the GitHub `owner/repo` of each repository of the
// platform manifest, written by `scripts/deck_ref_repos.py` (its `--check` says whether this file is what the manifest says).
// `rebuilt` is when a repository was made again on GitHub (its `created_at`), kept by a person: the pull request numbers started
// over and the old commits are gone, so what was written before that time is not linked. Used by `refReader.js`.
export default {
  "words": {
    "client": "claude-pwa-client",
    "型": "agent-template",
    "上流の型": "personal-template",
    "repo の型": "personal-template",
    "器": "manifest",
    "番人": "guard-dispatcher",
    "資料の道具": "pptx-agent-maker"
  },
  "repos": {
    "agent-template": "Synforger/Keel",
    "claude-code-statusline": "Synforger/Lantern",
    "claude-pwa-client": "Synforger/Window",
    "guard-dispatcher": "Synforger/Pitch",
    "manifest": "Synforger/Manifest",
    "personal-template": "Synforger/Cubit",
    "pptx-agent-maker": "Synforger/Plank"
  },
  "rebuilt": {
    "agent-template": "2026-12-27T12:33:47Z",
    "claude-code-statusline": "2026-12-27T12:33:52Z",
    "claude-pwa-client": "2026-12-27T12:33:56Z",
    "guard-dispatcher": "2026-12-27T12:34:00Z",
    "manifest": "2026-12-27T12:33:42Z",
    "personal-template": "2026-12-27T12:30:33Z",
    "pptx-agent-maker": "2026-12-27T12:33:33Z"
  }
}
