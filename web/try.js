// Plays the "Try it yourself" story of docs/web-page.md: the visitor plays Maya and tells the shared agent a
// decision, confirms it and hands a part to a helper, all from the recorded story in
// web/sessions/try/story.json. page.js loads the story and Relate and calls startTry (address ?try). This
// first version is a stub; the next piece fills it in. ESM; no outside library.
export function startTry(api) {
  api.setStatus('Try it yourself is not built yet.');   // filled in by the next piece
}
