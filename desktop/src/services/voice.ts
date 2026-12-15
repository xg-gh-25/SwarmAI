/**
 * Voice synthesis (TTS) API client.
 *
 * Calls the backend POST /api/voice/synthesize to convert text to MP3 audio.
 *
 * @module services/voice
 */

import { getApiBaseUrl } from './tauri';

/**
 * Synthesize text to MP3 audio via Amazon Polly.
 *
 * @param text - Text to speak (max 3000 chars)
 * @param language - BCP-47 language code (default "en-US")
 * @param voiceId - Optional Polly voice ID override
 * @returns MP3 audio as ArrayBuffer
 * @throws Error if synthesis fails
 */
export async function synthesizeSpeech(
  text: string,
  language?: string,
  voiceId?: string,
): Promise<ArrayBuffer> {
  const apiBase = getApiBaseUrl();
  const response = await fetch(`${apiBase}/api/voice/synthesize`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text,
      language: language || 'en-US',
      voice_id: voiceId || null,
    }),
  });

  if (!response.ok) {
    const detail = await response.text().catch(() => 'Unknown error');
    throw new Error(`TTS synthesis failed (${response.status}): ${detail}`);
  }

  return response.arrayBuffer();
}
