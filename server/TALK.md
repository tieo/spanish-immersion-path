# Talk

Serve server.call:app with Uvicorn and websockets on a private Unix socket.
The authenticated app proxy routes /api/voice/*, /static/talk.js,
/static/talk.css, /static/mouth.js, /static/capture.js and /talk-test/ to that socket.
Keep the original Host and forward the scheme. Use one worker to enforce
one live call per learner. Set SIP_STATE to a private writable directory,
SIP_ENVIRONMENT to the deployment name, and CODEX_HOME to an existing
ChatGPT subscription profile. The main app keeps its own database and
needs no Codex credentials.

The negotiated WebRTC connection carries live speech directly between
the browser and the voice service. Each completed turn sends at most
20 seconds of microphone PCM to the private worker for separate Astra
analysis. Pronunciation checks use ephemeral threads. The app persists
example words, a short phrase, a cue, count and focus in speech.db.
Disconnecting closes the media tracks and cancels pending checks.

The model for a voice session is requested at negotiation. The server
does not identify the model that ultimately speaks in its session event.
Slow down asks that voice to repeat slowly. It does not impose a fixed
playback ratio. Spanish R corrections are withheld because a synthesized
trill in connected speech was classified as a tap in two listening passes.

For call review, the private transcript table holds both speakers in order.
The start time is UTC. A partial turn has complete = 0, including when
the connection ends before the final caption. The application stores text
only. Read the latest call on the worker with this query.

```sql
select started, language, speaker, text, complete from transcript
where call_id = (select call_id from transcript order by id desc limit 1)
order by id;
```

Use natural learner speech for pronunciation checks. The learner ruled
out eSpeak as a stand-in for their voice (“Obviously don't use one of those”).
Keep recordings out of the repository. The voice on the call comes from
the subscriber's voice setting.

The pronunciation_checks table records audio duration and outcome per turn.
A completed check records the model acknowledged by the analysis thread.
This identifies the separate listener. The live WebRTC session returns no
model identity. A practice suggestion is not evidence of a detected error.

For automatic diagrams, set SIP_IPA_EN and SIP_IPA_ES to local copies of
the en_US and es_ES tab-separated word lists from
[ipa-dict](https://github.com/open-dict-data/ipa-dict). The worker looks
up the word as it arrives in the transcript. The first dictionary reading
provides a reference pronunciation. An unsupported spelling or symbol
leaves the conversation running. The coach can request a chart or timed
demonstration by voice. The independent acoustic check updates history
without starting a second reply.
