// The repositories behind Deck's reference links. `words` is what a book writes before a pull request number or a commit hash
// (`client #735`) and the repository it names, kept by a person; `repos` is the GitHub `owner/repo` of each repository of the
// platform manifest, written by `scripts/deck_ref_repos.py` (its `--check` says whether this file is what the manifest says).
// Used by `refReader.js`.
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
  }
}
