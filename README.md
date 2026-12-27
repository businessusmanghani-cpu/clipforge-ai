# ClipForge AI — deployable starter

A browser-based URL-to-Shorts app. Backend downloads supported public video URLs with yt-dlp, transcribes speech with Faster-Whisper, ranks transcript windows using a lightweight hook heuristic, burns subtitles, and exports vertical MP4 clips.

## Deploy on Render
1. Create a GitHub account/repository and upload the contents of this folder.
2. In Render choose **New → Blueprint**, connect that repository, and deploy `render.yaml`.
3. Open the generated `https://....onrender.com` URL.

Docker installs FFmpeg and Python dependencies. First request downloads the Whisper model and can take several minutes.

## Run locally (optional)
Requires Docker: `docker build -t clipforge .` then `docker run -p 8000:8000 clipforge`.

## Important limitations
- This is a working starter, not a production SaaS. The moment ranking is a transcript-based heuristic, not a trained virality predictor. Captions are automatic but sentence-level, with a basic subtitle style.
- It creates center-cropped 9:16 video; it does not yet detect/track a facecam or recompose gaming layouts.
- URL support depends on yt-dlp and the source's access rules. Private, age-gated, geo-blocked, live, or unsupported URLs may fail.
- Free hosting has strict CPU/RAM, request-duration, disk and sleep limits. Whisper transcription and video rendering may exceed free-tier resources; persistent storage/worker queue is needed for reliable production use. Generated files on ephemeral storage may be lost after restart.
- Use source videos you are authorized to process and follow each platform's terms.
