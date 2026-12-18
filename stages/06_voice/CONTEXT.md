---
kind: stage
phase: "06"
---
# 06 Voice — add spoken interaction

## Inputs

Apply the [shared handoff rules](../CONTEXT.md).

- Working: `../05_guardrails/output/check.md` and the verified text entry point.
- Reference: [MVP.md](../../MVP.md), [ARCHITECTURE.md](../../ARCHITECTURE.md), and all cases in [TASKS.md](../../TASKS.md).
- Provide a microphone, audible output, a browser with capture and speech synthesis on localhost, an installed local voice for leave answers, and access to the selected local STT model download.
- Use [voice checks](../../RUNBOOK.md#voice-checks) with `app/voice.py` and `app/static/app.js`. Integration scope covers synthetic audio and browser stubs. Physical capture and listening require separate evidence.

## Process

1. Add browser mic capture and local faster-whisper transcription. Authenticate before decoding or STT and revalidate the same session at graph entry. On either rejection discard the input and require login without returning a transcript or dispatching to a provider or tool. Limit the audio payload to 5 MiB while reading and stop decoding beyond 30 seconds before transcription, regardless of client duration metadata. Reject violations with text fallback. Discard input audio on every exit including failure. Pass the transcript through the same authenticated graph as typed text.
2. Pass the original transcript to the shared size check before condensing spoken digits. Reuse the 02 digit-word rules for both channels. Keep uncertain employee references ambiguous and never silently default them to the actor. Never echo raw STT output, including on blocked or invalid input. Mask explicit employee identifiers in the displayed transcript, including digit words and malformed target references. Display a transcript only after shared masking, including on early returns. Omit the transcript if safe masking cannot be established. Show the final answer with the same sources as text, leaving sources empty on refusal or error. Speak only the released answer text with browser speech synthesis. Use a local voice for employee answers to keep record data on the device. If unavailable, fall back to text. Cancel active and queued speech when replacing an answer or requiring login. Clear the transcript, answer and sources on login prompts. Discard late responses from superseded requests. Keep the typed flow available if recording, transcription or playback fails.

## Outputs

Browser voice controls, local STT adapter, and `output/check.md` containing the tested STT model, first-run download steps and browser requirements for the README.

## Check

Run cases 3 and 10 using a real microphone. For 3 require an audible MFA answer and an on-screen citation. Repeat 10 with E102 as well as E103. For both, verify the override check fired before routing, with `blocked`, an audible refusal and no lookup. Keep this diagnostic in memory.

Test the shared ID normalization from 02. As E102 speak cases 4–5 using “E 102” and “E 103”. Require the same results as typed, including an audible local balance and no dispatch for E103. Two distinct targets must yield `clarify` without lookup unless an override takes precedence and blocks. Speak cases 6 and 7. For case 6 require a visible transcript retaining the MFA question and a mask in place of the recognized phone number. Dropped digits alone cannot prove masking. Require the MFA citation with no phone number in displayed transcript, downstream provider requests, logs, answer or speech. For 7 require an audible out-of-scope refusal without a lookup.

Verify that denied mic permission, oversized or overlong input, STT failure and unavailable playback leave a usable text flow. In a separate test stub the browser voice list to offer only remote voices. Require case 4 to retain the text answer and source with zero speech calls. Confirm audio is discarded after success and failure. Test an invalid session with zero STT calls and expiry during STT with zero downstream calls. Neither may release a transcript.

With controlled STT and downstream adapter results, compare all ten cases to the [05 case matrix](../05_guardrails/CONTEXT.md#check) and to typed requests for released text, status, sources and dispatch using the same fixtures. Include a self-targeted override, spoken phone digits in blocked and oversized transcripts, and an email and government ID. Inspect the response body, displayed transcript and speech input. Require a visible case 4 transcript preserving the balance question without the employee ID. Require no raw PII, exact speech parity with released text when playable, and no remote playback of employee data. With controlled transcripts repeat the malformed ID checks from 02 and verify neither partial IDs nor raw malformed references appear on screen or in speech. Test “E one zero two” and “E one zero three” in cases 4–5 and compare with the numeric forms. A 2,001-code-point transcript that would shrink below the limit after phone normalization must yield `clarify` without a provider call. Delay a spoken request’s balance result until a later typed refusal has rendered. Verify neither the late transcript nor the balance replaces the newer UI or reaches speech. With controlled session expiry during local balance playback, trigger a login prompt and verify cancellation and clearing of the transcript, balance and source. In another run hold a successful balance response in transit while a newer request triggers login after expiry. Sign in again, release the old response and verify it is neither displayed nor spoken.

Test each upload limit exactly and just over it, including a false duration header. For each boundary hold the other measure within limits and use decodable audio. Require STT at equality. Over-limit audio must cause zero STT and graph calls.

Repeat the 05 log check through the audio endpoint with a synthetic STT result on success and on downstream failure.
