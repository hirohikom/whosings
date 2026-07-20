import streamlit as st
from pydub import AudioSegment
from pydub.silence import detect_nonsilent
import io
import pandas as pd
import torch
import subprocess
import os
import shutil

st.set_page_config(page_title="Whosings PoC", layout="wide")

st.title("🎤 Whosings - 伴奏分離 ＆ 歌割りアノテーションツール")
st.write("通常の音源（MP3/WAV）をアップロードすると、GPUでボーカルを分離し、フレーズごとに分解します。")

# GPUの認識状態をチェック
device = "cuda" if torch.cuda.is_available() else "cpu"
if device == "cuda":
    st.success(f"🎮 NVIDIA GPU が認識されました: {torch.cuda.get_device_name(0)} を使用します。")
else:
    st.warning("⚠️ GPUが認識されなかったため、CPUで処理します（時間がかかります）。")

MEMBERS = ["莉杏", "友里亜", "その他ソロ", "2人ユニゾン", "全員", "未定"]

# セッション状態の初期化
if "vocals_audio" not in st.session_state:
    st.session_state.vocals_audio = None
if "chunks_data" not in st.session_state:
    st.session_state.chunks_data = []
if "annotations" not in st.session_state:
    st.session_state.annotations = {}

# ─── 改善点①: サイドバーに強力なリセットボタンを配置 ───
st.sidebar.header("🛠️ パラメーター調整")
min_silence_len = st.sidebar.slider("無音とみなす最小長さ (ミリ秒)", 100, 2000, 500, step=50)
silence_thresh = st.sidebar.slider("無音のしきい値 (dBFS)", -60, -10, -40, step=1)

st.sidebar.markdown("---")
if st.sidebar.button("🗑️ 全データをクリアしてリセット", type="primary"):
    # セッションを完全に初期化して画面を即リロード
    for key in ["vocals_audio", "chunks_data", "annotations"]:
        if key in st.session_state:
            st.session_state[key] = None if key == "vocals_audio" else ([] if key == "chunks_data" else {})
    st.rerun()

# ファイルアップローダー
uploaded_file = st.file_uploader("音楽ファイル（WAVまたはMP3）を選択してください", type=["wav", "mp3"])

if uploaded_file is not None:
    
    # ─── ステップ 0: Demucsによる音源分離 ───
    if st.button("🎸 ボーカル分離（Demucs）を実行する") or st.session_state.vocals_audio is not None:
        
        if st.session_state.vocals_audio is None:
            with st.spinner("Demucsでボーカル音源を抽出中..."):
                input_path = f"temp_input.{uploaded_file.name.split('.')[-1]}"
                with open(input_path, "wb") as f:
                    f.write(uploaded_file.getbuffer())
                
                cmd = ["demucs", "--two-stems=vocals", "-d", device, input_path]
                subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                
                folder_name = os.path.splitext(input_path)[0]
                vocals_path = f"separated/htdemucs/{folder_name}/vocals.wav"
                
                if os.path.exists(vocals_path):
                    st.session_state.vocals_audio = AudioSegment.from_file(vocals_path)
                    st.success("✨ ボーカルの分離が完了しました！")
                    os.remove(input_path)
                    shutil.rmtree("separated")
                else:
                    st.error("分離処理に失敗しました。")
        
        sound = st.session_state.vocals_audio
        duration_sec = len(sound) / 1000.0
        
        st.audio(sound.export(format="wav").read(), format="audio/wav")
        st.caption("分離されたボーカル音声（プレビュー）")

        st.markdown("---")

        # ─── 改善点②: ボタンが押されたら「常に最新のパラメータで再計算」するロジックに修正 ───
        if st.button("🚀 以上の設定でフレーズ自動分解を実行（やり直しもここをクリック）"):
            with st.spinner("設定されたパラメータで無音区間を解析中..."):
                nonsilent_regions = detect_nonsilent(
                    sound, 
                    min_silence_len=min_silence_len, 
                    silence_thresh=silence_thresh
                )
                st.session_state.chunks_data = nonsilent_regions
                # 分割し直すのでアノテーションの枠も初期化
                st.session_state.annotations = {i: "未定" for i in range(len(nonsilent_regions))}

        # フレーズデータが存在する場合のみUIを展開（ポチポチ選んでいる間も消えずに維持されます）
        if len(st.session_state.chunks_data) > 0:
            st.success(f"🎬 現在の設定で {len(st.session_state.chunks_data)} 個のフレーズに分解されています。")
            
            col1, col2 = st.columns([2, 1])

            with col1:
                st.subheader("📝 ステップ2：歌割りアノテーション")
                for i, (start_ms, end_ms) in enumerate(st.session_state.chunks_data):
                    start_sec = start_ms / 1000.0
                    end_sec = end_ms / 1000.0
                    
                    with st.expander(f"🎵 フレーズ #{i+1} ({start_sec:.1f}秒 〜 {end_sec:.1f}秒)", expanded=True):
                        chunk_audio = sound[start_ms:end_ms]
                        buffer = io.BytesIO()
                        chunk_audio.export(buffer, format="wav")
                        
                        audio_col, select_col = st.columns([2, 1])
                        with audio_col:
                            st.audio(buffer.getvalue(), format="audio/wav")
                        with select_col:
                            current_label = st.session_state.annotations.get(i, "未定")
                            default_index = MEMBERS.index(current_label) if current_label in MEMBERS else len(MEMBERS)-1
                            
                            chosen_member = st.selectbox(
                                "担当", MEMBERS, index=default_index, key=f"select_{i}"
                            )
                            st.session_state.annotations[i] = chosen_member

            with col2:
                st.subheader("📊 ステップ3：歌割り解析結果")
                results = []
                for i, (start_ms, end_ms) in enumerate(st.session_state.chunks_data):
                    results.append({
                        "フレーズ": f"#{i+1}",
                        "開始": f"{start_ms / 1000.0:.1f}秒",
                        "終了": f"{end_ms / 1000.0:.1f}秒",
                        "担当": st.session_state.annotations.get(i, "未定")
                    })
                
                df = pd.DataFrame(results)
                st.dataframe(df, use_container_width=True, hide_index=True)

                st.write("▼ パート獲得数")
                stats = df["担当"].value_counts()
                st.bar_chart(stats)
                
                csv = df.to_csv(index=False).encode('utf-8')
                st.download_button(
                    label="📥 CSVで保存する",
                    data=csv,
                    file_name="singing_distribution.csv",
                    mime="text/csv",
                )