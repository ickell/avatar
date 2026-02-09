import { useState, useRef, useEffect } from "react";
import "./test.css";

const API_BASE_URL = "http://127.0.0.1:8000";

const UI_STEP = {
  IDLE: "idle",
  QUESTION: "question",
  RECORDING: "recording",
  FEEDBACK: "feedback",
};

function withTimeout(promise, ms, message) {
  let t;
  const timeout = new Promise((_, reject) => {
    t = setTimeout(() => reject(new Error(message)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(t));
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function pickBestMimeType() {
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4", // safari 계열 대비(지원 여부는 브라우저마다)
  ];
  for (const c of candidates) {
    if (window.MediaRecorder?.isTypeSupported?.(c)) return c;
  }
  return "";
}

function Test() {
  const [uiStep, setUiStep] = useState(UI_STEP.IDLE);
  const [status, setStatus] = useState("아바타 엔진 대기 중...");
  const [isConnected, setIsConnected] = useState(false);
  const [isSdkReady, setIsSdkReady] = useState(false);

  const [imagePreview, setImagePreview] = useState(null);
  const [sessionId, setSessionId] = useState(null);

  const [question, setQuestion] = useState(null);
  const [transcript, setTranscript] = useState(null);
  const [pron, setPron] = useState(null);
  const [feedback, setFeedback] = useState(null);
  const [nextQuestion, setNextQuestion] = useState(null);

  const avatarVideoRef = useRef(null);
  const avatarAudioRef = useRef(null);
  const synthesizerRef = useRef(null);
  const peerConnectionRef = useRef(null);

  const mediaRecorderRef = useRef(null);
  const recordedChunks = useRef([]);
  const micStreamRef = useRef(null);
  const fileInputRef = useRef(null);

  const MIN_FEEDBACK_MS = 4000;

  useEffect(() => {
    const timer = setInterval(() => {
      if (window.SpeechSDK?.AvatarSynthesizer) {
        setIsSdkReady(true);
        setStatus("엔진 로드 완료");
        clearInterval(timer);
      }
    }, 300);
    return () => clearInterval(timer);
  }, []);

  const resetForNewImage = () => {
    setImagePreview(null);
    setSessionId(null);
    setQuestion(null);
    setTranscript(null);
    setPron(null);
    setFeedback(null);
    setNextQuestion(null);
    setUiStep(UI_STEP.IDLE);
    if (fileInputRef.current) fileInputRef.current.value = "";
    setStatus(isConnected ? "이미지를 업로드 해주세요." : "엔진 로드 완료");
  };

  const initializeWebRTC = async () => {
    if (!isSdkReady) return;
    setStatus("Azure 인증 및 WebRTC 연결 중...");

    try {
      const tokenResp = await fetch(`${API_BASE_URL}/api/get-speech-token`);
      if (!tokenResp.ok) throw new Error("get-speech-token failed");
      const { token, region } = await tokenResp.json();

      const iceResp = await fetch(`${API_BASE_URL}/api/get-avatar-ice`);
      if (!iceResp.ok) throw new Error("get-avatar-ice failed");
      const iceRaw = await iceResp.json();

      const iceServers = [
        { urls: iceRaw.Urls, username: iceRaw.Username, credential: iceRaw.Password },
      ];

      const sdk = window.SpeechSDK;
      const speechConfig = sdk.SpeechConfig.fromAuthorizationToken(token, region);
      speechConfig.speechSynthesisVoiceName = "en-US-AvaMultilingualNeural";

      const avatarConfig = new sdk.AvatarConfig("lisa", "casual-sitting");
      const synthesizer = new sdk.AvatarSynthesizer(speechConfig, avatarConfig);
      synthesizerRef.current = synthesizer;

      const pc = new RTCPeerConnection({ iceServers });
      peerConnectionRef.current = pc;
      pc.addTransceiver("video", { direction: "recvonly" });
      pc.addTransceiver("audio", { direction: "recvonly" });

      pc.ontrack = (event) => {
        const stream = event.streams?.[0];
        if (!stream) return;
        if (event.track.kind === "video") avatarVideoRef.current.srcObject = stream;
        if (event.track.kind === "audio") avatarAudioRef.current.srcObject = stream;
      };

      await withTimeout(
        synthesizer.startAvatarAsync(pc),
        20000,
        "startAvatarAsync timeout (20s). ICE/Network/Firewall 가능성 큼"
      );

      try { await avatarVideoRef.current?.play?.(); } catch {}
      try { await avatarAudioRef.current?.play?.(); } catch {}

      setIsConnected(true);
      setStatus("✅ 아바타 연결 완료. 이미지를 업로드 해주세요.");
    } catch (err) {
      console.error(err);
      setStatus(`❌ WebRTC 연결 실패: ${err?.message ?? String(err)}`);
    }
  };

  const handleFileUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setImagePreview(URL.createObjectURL(file));
    setStatus("상황 분석 중...");

    const formData = new FormData();
    formData.append("image", file);

    try {
      const resp = await fetch(`${API_BASE_URL}/api/vision-coach/question`, {
        method: "POST",
        body: formData,
      });
      if (!resp.ok) throw new Error("question api failed");

      const data = await resp.json();

      setSessionId(data.session_id);
      setQuestion(data.question_en);
      setUiStep(UI_STEP.QUESTION);

      if (synthesizerRef.current) {
        setStatus("코치가 말하는 중...");
        await synthesizerRef.current.speakTextAsync(data.question_en);
        setStatus("🎤 녹음 버튼을 눌러 답변하세요.");
      }
    } catch (err) {
      console.error(err);
      setStatus("분석 처리 중 오류 발생");
    }
  };

  // ✅ 마이크 품질 개선: echo/noise/auto gain 활성화
  const startRecording = async () => {
    recordedChunks.current = [];

    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });

    micStreamRef.current = stream;

    const mimeType = pickBestMimeType();
    const rec = mimeType
      ? new MediaRecorder(stream, { mimeType })
      : new MediaRecorder(stream);

    mediaRecorderRef.current = rec;

    rec.ondataavailable = (e) => {
      if (e.data.size > 0) recordedChunks.current.push(e.data);
    };

    rec.onstop = async () => {
      try {
        micStreamRef.current?.getTracks()?.forEach((t) => t.stop());
      } catch {}
      micStreamRef.current = null;

      await sendAudioForFeedback();
    };

    rec.start();
    setUiStep(UI_STEP.RECORDING);
    setStatus(`🔴 녹음 중... (${mimeType || "default mime"})`);
  };

  const stopRecording = () => {
    try {
      mediaRecorderRef.current?.stop();
    } catch {}
  };

  // 피드백 → 아바타가 읽음 → 다음 질문으로 자동 진입
  const sendAudioForFeedback = async () => {
    setStatus("피드백 분석 중...");

    const audioBlob = new Blob(recordedChunks.current, { type: "audio/webm" });

    // ✅ 너무 짧은 녹음은 STT 실패율이 높음
    if (audioBlob.size < 4000) {
      setUiStep(UI_STEP.QUESTION);
      setStatus("음성이 너무 짧아요. 다시 한 번 더 길게 말해볼래요?");
      return;
    }

    const formData = new FormData();
    formData.append("session_id", sessionId);
    formData.append("audio", audioBlob, "answer.webm");

    try {
      const resp = await fetch(`${API_BASE_URL}/api/vision-coach/feedback`, {
        method: "POST",
        body: formData,
      });
      if (!resp.ok) throw new Error("feedback api failed");

      const data = await resp.json();

      setTranscript(data.transcript);
      setPron(data.pronunciation_assessment);
      setFeedback(data.feedback);
      setNextQuestion(data.next_question || null);
      setUiStep(UI_STEP.FEEDBACK);

      const minHold = sleep(MIN_FEEDBACK_MS);

      const speak = (async () => {
        if (synthesizerRef.current && data.feedback_script) {
          setStatus("코치가 피드백을 말하는 중...");
          try {
            await synthesizerRef.current.speakTextAsync(data.feedback_script);
          } catch (e) {
            console.warn("speakTextAsync failed:", e);
          }
        }
      })();

      await Promise.all([minHold, speak]);

      const nq =
        data.next_question ||
        (data.feedback?.next_turn?.followup_question ?? null);

      if (nq) {
        setQuestion(nq);
        setUiStep(UI_STEP.QUESTION);
        setStatus("🎤 다음 질문입니다. 녹음 버튼을 눌러 답변하세요.");
      } else {
        setStatus("피드백 완료. 다음 질문 생성 실패(서버 응답 확인 필요).");
      }
    } catch (err) {
      console.error(err);
      setStatus("피드백 실패");
      alert("피드백 전송 실패");
      setUiStep(UI_STEP.QUESTION);
    }
  };

  const closePanel = () => {
    try { synthesizerRef.current?.close(); } catch {}
    try { peerConnectionRef.current?.close(); } catch {}
    try { micStreamRef.current?.getTracks()?.forEach((t) => t.stop()); } catch {}
    micStreamRef.current = null;

    synthesizerRef.current = null;
    peerConnectionRef.current = null;

    setIsConnected(false);
    resetForNewImage();
    setStatus("엔진 로드 완료");
  };

  const renderPronSummary = () => {
    const sum = pron?.summary;
    if (!sum) return null;
    return (
      <div className="card">
        <h3>🗣️ Pronunciation (Azure)</h3>
        <ul>
          <li>PronScore: {sum.pronScore ?? "-"}</li>
          <li>Accuracy: {sum.accuracyScore ?? "-"}</li>
          <li>Fluency: {sum.fluencyScore ?? "-"}</li>
          <li>Completeness: {sum.completenessScore ?? "-"}</li>
          <li>Prosody: {sum.prosodyScore ?? "-"}</li>
        </ul>
      </div>
    );
  };

  const renderFeedback = () => {
    if (!feedback) return null;
    return (
      <>
        <div className="card">
          <h3>🔤 Your transcript</h3>
          <p style={{ whiteSpace: "pre-wrap" }}>{feedback.transcript || transcript || "-"}</p>
        </div>
        {renderPronSummary()}
      </>
    );
  };

  return (
    <div className="page">
      <nav className="navbar">
        <h1 className="logo">Vision Coach</h1>
        <div style={{ display: "flex", gap: 8 }}>
          {isConnected && (
            <button onClick={resetForNewImage} className="close-btn">
              새 이미지 업로드
            </button>
          )}
          {isConnected && (
            <button onClick={closePanel} className="close-btn">
              세션 종료
            </button>
          )}
        </div>
      </nav>

      <main className="container">
        <section className="left-panel" style={{ flex: 1.2 }}>
          <div
            style={{
              width: "100%",
              aspectRatio: "16/9",
              background: "#000",
              borderRadius: "24px",
              overflow: "hidden",
              position: "relative",
            }}
          >
            <video
              ref={avatarVideoRef}
              autoPlay
              playsInline
              muted
              style={{ width: "100%", height: "100%", objectFit: "cover" }}
            />
            <audio ref={avatarAudioRef} autoPlay />

            {!isConnected && (
              <div
                className="avatar-overlay"
                style={{
                  position: "absolute",
                  inset: 0,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  background: "rgba(0,0,0,0.35)",
                }}
              >
                <button onClick={initializeWebRTC} disabled={!isSdkReady} className="connect-btn">
                  {isSdkReady ? "🔌 initializeWebRTC()" : "SDK Loading..."}
                </button>
              </div>
            )}
          </div>

          <div className="status-label" style={{ textAlign: "center", marginTop: 12 }}>
            {status}
          </div>
        </section>

        <section className="right-panel" style={{ flex: 0.8 }}>
          <div className="interaction-card">
            <div className="image-box">
              {imagePreview ? (
                <img src={imagePreview} style={{ width: "100%", borderRadius: 12 }} alt="preview" />
              ) : (
                <div className="placeholder">상황 이미지를 업로드하세요</div>
              )}

              {isConnected && uiStep === UI_STEP.IDLE && (
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*"
                  onChange={handleFileUpload}
                  className="file-input"
                />
              )}
            </div>

            {uiStep === UI_STEP.QUESTION && (
              <div className="step-content">
                <h3>💬 Coach</h3>
                <p>{question}</p>
                <button onClick={startRecording} className="record-btn">
                  🎤 녹음 시작
                </button>
              </div>
            )}

            {uiStep === UI_STEP.RECORDING && (
              <div className="step-content recording">
                <h3>🔴 녹음 중...</h3>
                <button onClick={stopRecording} className="stop-btn">
                  녹음 완료
                </button>
              </div>
            )}

            {uiStep === UI_STEP.FEEDBACK && (
              <div className="step-content">
                <h3>✅ 피드백</h3>
                {renderFeedback()}
                <p style={{ marginTop: 12, color: "#94a3b8" }}>
                  (아바타가 말이 끝나면 자동으로 다음 질문으로 넘어갑니다.)
                </p>
              </div>
            )}

            {uiStep === UI_STEP.IDLE && (
              <div className="step-content">
                <h3>📷 Start</h3>
                <p>아바타 연결 후 이미지를 업로드하면 대화가 시작돼요.</p>
              </div>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}

export default Test;
