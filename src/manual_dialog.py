import html
from typing import List, Optional, Tuple

from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from icons import get_icon

BASE_CSS = """
<style>
  body {
    font-family: '맑은 고딕', 'Malgun Gothic', sans-serif;
    color: #1E293B;
    font-size: 13px;
    line-height: 1.65;
    margin: 0;
    padding: 6px 10px 16px 10px;
  }
  h1 {
    font-size: 20px;
    color: #0F172A;
    margin: 0 0 10px 0;
    padding-bottom: 8px;
    border-bottom: 2px solid #2563EB;
  }
  h2 {
    font-size: 15px;
    color: #1D4ED8;
    margin: 18px 0 8px 0;
  }
  p { margin: 6px 0; }
  ul, ol { margin: 6px 0 10px 18px; padding: 0; }
  li { margin: 5px 0; }
  .card {
    background-color: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 12px 14px;
    margin: 10px 0;
  }
  .tip {
    background-color: #EFF6FF;
    border-left: 4px solid #2563EB;
    padding: 10px 12px;
    margin: 10px 0;
    color: #1E3A8A;
  }
  .warn {
    background-color: #FFFBEB;
    border-left: 4px solid #D97706;
    padding: 10px 12px;
    margin: 10px 0;
    color: #92400E;
  }
  .purple {
    background-color: #F5F3FF;
    border-left: 4px solid #7C3AED;
    padding: 10px 12px;
    margin: 10px 0;
    color: #4C1D95;
  }
  .green {
    background-color: #ECFDF5;
    border-left: 4px solid #059669;
    padding: 10px 12px;
    margin: 10px 0;
    color: #065F46;
  }
  .key {
    background-color: #E2E8F0;
    color: #0F172A;
    border: 1px solid #94A3B8;
    padding: 1px 6px;
    font-weight: bold;
    font-size: 12px;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    margin: 10px 0;
    font-size: 12.5px;
  }
  th {
    background-color: #EFF6FF;
    color: #1E3A8A;
    text-align: left;
    padding: 8px 10px;
    border: 1px solid #BFDBFE;
  }
  td {
    padding: 7px 10px;
    border: 1px solid #E2E8F0;
    vertical-align: top;
  }
  tr:nth-child(even) td { background-color: #F8FAFC; }
</style>
"""


def _k(val: str) -> str:
    txt = html.escape(val or "미지정")
    return f'<span class="key">{txt}</span>'


def build_manual_sections(storage=None) -> List[Tuple[str, str]]:
    gh = (storage.settings.get("global_hotkeys", {}) if storage else {}) or {}
    th = (storage.settings.get("tool_hotkeys", {}) if storage else {}) or {}
    ah = (storage.settings.get("action_hotkeys", {}) if storage else {}) or {}

    hk_rect_cap = gh.get("fixed_capture", "Ctrl+Shift+1")
    hk_free_cap = gh.get("freeform_capture", "Ctrl+Shift+2")
    hk_hist_cap = gh.get("open_history", "Ctrl+Shift+3")

    hk_rect = th.get("rect", "R")
    hk_circle = th.get("circle", "O")
    hk_arrow = th.get("arrow", "A")
    hk_pen = th.get("pen", "P")
    hk_hl = th.get("highlighter", "H")
    hk_text = th.get("text", "T")
    hk_eraser = th.get("eraser", "E")
    hk_mosaic = th.get("mosaic", "M")
    hk_blur = th.get("blur", "B")
    hk_crop = th.get("crop", "C")
    hk_select = th.get("select", "V")

    hk_save = ah.get("save", "Ctrl+S")
    hk_copy = ah.get("copy", "Ctrl+C")
    hk_undo = ah.get("undo", "Ctrl+Z")
    hk_redo = ah.get("redo", "Ctrl+Y")
    hk_paste = ah.get("paste", "Ctrl+V")
    hk_del = ah.get("delete", "Delete")

    return [
        (
            "🚀  30초 시작하기",
            BASE_CSS
            + f"""
            <h1>🚀 Capture Studio Lite 30초 시작하기</h1>
            <p><b>Capture Studio Lite</b>는 화면 캡처부터 이미지 편집까지 인터넷 없이 PC에서 바로 끝내는 가볍고 빠른 캡처 도구입니다. 정식 Capture Studio에서 무거운 AI 기능을 덜어내고 매일 쓰는 기능만 담았습니다.</p>

            <div class="card">
              <h2>딱 3단계로 끝내는 기본 사용법</h2>
              <ol>
                <li><b>캡처 시작</b>: 실행창의 <b>[직접지정]</b> 버튼을 누르거나, 어느 화면에서나 {_k(hk_rect_cap)} 을 누르세요.</li>
                <li><b>영역 드래그</b>: 원하는 부분을 마우스로 드래그한 뒤 <b>왼쪽 버튼을 떼면</b> 즉시 편집창이 열립니다. (동시에 자동 저장 &amp; 클립보드 복사 완료!)</li>
                <li><b>편집 후 붙여넣기</b>: 화살표·사각형·텍스트·모자이크로 꾸민 뒤 상단 <b>[복사]</b> ({_k(hk_copy)})를 눌러 문서나 메신저에 {_k(hk_paste)} 로 바로 붙여넣으세요.</li>
              </ol>
            </div>

            <div class="warn">
              <b>⚠️ 단축키는 사용자 설정에 따라 달라질 수 있습니다</b><br/>
              Capture Studio Lite는 모든 단축키를 내가 원하는 키로 바꿀 수 있습니다. 현재 적용된 단축키는 <b>실행창·편집창의 각 아이콘 아래</b>에 항상 표시되므로, 단축키를 변경하셨다면 아이콘 아래 표시를 기준으로 사용해 주세요.
            </div>

            <div class="green">
              <b>💡 창을 닫아도 꺼지지 않아요 (트레이 상주)</b><br/>
              실행창이나 편집창의 <b>X(닫기)</b> 버튼을 눌러도 프로그램이 종료되지 않고 윈도우 우측 하단 <b>트레이(시계 옆 ▲)</b>에서 대기합니다. 언제든 {_k(hk_rect_cap)} 으로 바로 캡처할 수 있으며, 완전히 끄려면 트레이 아이콘 우클릭 → <b>[완전 종료]</b>를 선택하세요.
            </div>
            """,
        ),
        (
            "📸  화면 캡처 방법",
            BASE_CSS
            + f"""
            <h1>📸 4가지 화면 캡처 방법 &amp; 이력 관리</h1>
            <table>
              <tr><th style="width:22%">캡처 방식</th><th style="width:24%">현재 단축키 (변경 가능)</th><th>언제 쓰면 좋나요?</th></tr>
              <tr>
                <td><b>직접지정</b></td>
                <td>{_k(hk_rect_cap)}</td>
                <td>가장 자주 쓰는 방식! 마우스로 사각형을 드래그하고 손을 떼는 즉시 편집창으로 열립니다.</td>
              </tr>
              <tr>
                <td><b>자유형</b></td>
                <td>{_k(hk_free_cap)}</td>
                <td>마우스로 자유롭게 그린 모양 그대로 오려내며, 바깥쪽은 <b>투명 PNG</b>로 저장됩니다.</td>
              </tr>
              <tr>
                <td><b>전체화면</b></td>
                <td>실행창 / 새캡처 ▾</td>
                <td>연결된 모니터 화면 전체를 클릭 한 번으로 고해상도 캡처합니다.</td>
              </tr>
              <tr>
                <td><b>크기지정</b></td>
                <td>실행창 / 새캡처 ▾</td>
                <td><b>800×600</b> 등 정확한 픽셀 크기나 프리셋을 지정해 위치를 맞춘 뒤 {_k('Enter')} 로 캡처합니다.</td>
              </tr>
            </table>
            <p>※ 캡처 도중 취소하고 싶으면 {_k('ESC')} 키를 누르세요.</p>

            <h2>📂 자동 저장 &amp; 최근 캡처 목록 (최대 999장)</h2>
            <ul>
              <li>캡처 즉시 지정한 폴더(기본: <code>문서\\CaptureStudioLite\\Captures\\날짜</code>)에 <b>고해상도 무손실 PNG</b>로 자동 저장됩니다.</li>
              <li>편집창 오른쪽 <b>[최근 캡처]</b> 탭에서 최근 100장을 썸네일로 빠르게 볼 수 있고, 검색창에 파일명을 입력하면 폴더 전체를 검색합니다.</li>
              <li>하단 <b>[폴더]</b> 버튼으로 저장 폴더를 바로 열거나, <b>[모두저장]</b>으로 여러 장을 PNG/JPG/WEBP로 일괄 변환할 수 있습니다.</li>
            </ul>
            """,
        ),
        (
            "🎨  이미지 편집 · 텍스트",
            BASE_CSS
            + f"""
            <h1>🎨 이미지 편집 &amp; 텍스트 꾸미기</h1>

            <h2>1. 도형 · 펜 · 형광펜 · 모자이크 · 블러 · 즉시 자르기</h2>
            <table>
              <tr><th style="width:24%">도구</th><th>핵심 사용 팁</th></tr>
              <tr><td><b>사각형 · 원형 · 화살표</b></td><td>{_k('Shift')} 를 누른 채 드래그하면 <b>정사각형 · 정원 · 곧은 직선</b>으로 그려집니다.<br/><b>[도형 채우기]</b> 체크 시 내부 색상과 불투명도(10~100%)를 조절할 수 있습니다.</td></tr>
              <tr><td><b>색상 / 채우기색 팔레트</b></td><td>버튼을 누르면 <b>대표 24색 팔레트</b>가 펼쳐지며, 자주 쓰는 색에 <b>1~5번 단축키</b>를 지정(색상 우클릭)하면 해당 색이 <b>맨 앞(1~5번 순서)</b>에 번호가 표시된 채 배치됩니다.<br/>색상창이 열려 있을 때는 도구 단축키와 충돌 없이 <b>1~5 키가 색상 선택에 최우선</b> 적용됩니다. 아래 <b>[🎨 세부 색상 직접 설정...]</b>도 지원합니다.</td></tr>
              <tr><td><b>펜 · 형광펜</b></td><td>{_k('Shift')} 를 누르면 직선으로 그어집니다. 형광펜은 글자가 가려지지 않도록 투명도를 15~80%로 조절할 수 있습니다.</td></tr>
              <tr><td><b>모자이크 · 블러</b></td><td>상단 바의 <b>[□ 사각] / [○ 원형]</b> 버튼으로 모양을 선택할 수 있으며, {_k('Shift')} 를 누르면 <b>정사각형 / 정원</b>으로 깔끔하게 가릴 수 있습니다.</td></tr>
              <tr><td><b>즉시 자르기</b></td><td><b>[자르기]</b> 선택 후 드래그하고 <b>마우스를 떼는 즉시 잘리며</b> 동시에 클립보드 복사 및 최근 목록에 저장됩니다! {_k('Shift')} 를 누르고 드래그하면 <b>1:1 정사각형</b>으로 잘립니다.</td></tr>
              <tr><td><b>지우개 · 선택</b></td><td><b>지우개</b>로 문지르거나 <b>선택</b> 도구(또는 객체 우클릭)로 그린 객체만 골라 이동·크기 조절·개별 삭제({_k(hk_del)})할 수 있습니다.</td></tr>
            </table>

            <div class="tip">
              <b>💡 마우스 휠 &amp; 메뉴 크기 조절 (초간편 꿀팁!)</b><br/>
              • {_k('Alt + 마우스 휠')} : 현재 도구의 <b>굵기 / 브러시 크기 / 모자이크 강도</b>를 1~50px 사이에서 즉시 조절 ({_k('Shift+Alt+휠')}은 2씩 빠르게 변경)<br/>
              • {_k('Ctrl + 마우스 휠')} : 편집 화면 <b>확대 / 축소</b><br/>
              • <b>메뉴크기 (70%~140%)</b> : 상단 바 또는 <b>[설정]</b>에서 아이콘과 글자 크기를 자유롭게 늘리거나 줄일 수 있으며, 창 크기에 맞춰 <b>자동 반응형</b>으로 조절됩니다.<br/>
              • <b>자동 설정 저장</b> : 굵기·색상·투명도·모양·메뉴 크기 등 모든 설정은 바꾸는 즉시 <b>자동 저장</b>됩니다.
            </div>

            <h2>2. 텍스트 입력 &amp; 사진 합성</h2>
            <ul>
              <li><b>[텍스트]</b> 선택 후 클릭하면 팝업 없이 바로 그 자리에 글자를 입력하며, <b>가로(좌/중/우)·세로(상/세로중/하) 정렬, 대표 색상 팔레트, 배경색, 테두리(색상·굵기)</b>를 지원합니다. 확정({_k('Ctrl+Enter')}) 후에도 <b>더블클릭</b>으로 수정 가능합니다.</li>
              <li>탐색기에서 사진 파일을 편집 화면으로 <b>드래그</b>하거나 {_k(hk_paste)} 로 다른 사진을 현재 캡처 위에 합성할 수 있습니다.</li>
            </ul>
            """,
        ),
        (
            "🪶  라이트 버전 안내",
            BASE_CSS
            + """
            <h1>🪶 Capture Studio Lite — 정식 버전과 달라진 점</h1>
            <p><b>Capture Studio Lite</b>는 정식 <b>Capture Studio</b>에서 무겁고 복잡한 AI 기능을 덜어내고, 매일 쓰는 캡처·편집 기능에만 집중한 가벼운 버전입니다.</p>

            <div class="green">
              <h2>✓ 그대로 들어 있는 기능</h2>
              <ul>
                <li><b>캡처 4종</b>: 직접지정(사각형) · 자유형(투명 PNG) · 전체화면 · 크기지정(프리셋/픽셀)</li>
                <li><b>편집기 전체</b>: 사각형 · 원형 · 화살표 · 펜 · 형광펜 · 지우개 · 수동 모자이크 · 블러 · 즉시 자르기 · 인라인 텍스트</li>
                <li><b>사진 합성</b>: 사진 붙여넣기(대표 색상 팔레트 포함) · 탐색기 드래그&amp;드롭 · 실행취소/다시실행 · 굵기 조절</li>
                <li><b>편의 기능</b>: 시스템 트레이 상주 · 전역 단축키 · 단축키 사용자 지정 · 날짜별 자동 저장 · 999장 이력 · 파일명 검색</li>
                <li><b>설정 백업</b>: JSON 백업/복원 · 내 설정 포함 설치 EXE 생성</li>
              </ul>
            </div>

            <div class="card">
              <h2>정식 Capture Studio에서 덜어낸 기능</h2>
              <ul>
                <li>AI 모델을 이용한 이미지 화질 향상(고해상도 업스케일)</li>
                <li>AI 자동 객체 분리·자동 배경 분리(자유형/사각형/클릭 배경색 분리, 보정 브러시)</li>
                <li>드래그 영역 글자 인식(텍스트 추출)</li>
                <li>자동 얼굴 가리기</li>
              </ul>
              <p>이 기능들이 필요하면 정식 <a href="https://github.com/Kimtaeyoun0917/capture-studio">Capture Studio</a>를 사용하세요.</p>
            </div>

            <div class="tip">
              <b>💡 왜 가벼워졌나요?</b><br/>
              내장 AI 모델과 무거운 영상 처리 라이브러리를 더 이상 싣지 않아 프로그램이 작아지고 시작이 빨라집니다.
              수동 모자이크·블러는 Pillow와 PyQt5만으로 PC 안에서 바로 처리되며, 인터넷 연결은 필요 없습니다.
            </div>
            """,
        ),
        (
            "⌨️  단축키 · 설정 백업",
            BASE_CSS
            + f"""
            <h1>⌨️ 단축키 안내 &amp; 설정 백업/복원</h1>

            <div class="warn">
              <b>⚠️ 중요: 단축키는 사용자가 원하는 키로 자유롭게 변경할 수 있습니다!</b><br/>
              아래 표는 <b>현재 내 PC에 설정된 단축키</b>와 <b>초기 기본값</b>을 함께 보여줍니다.<br/>
              단축키를 변경한 경우 기본값 대신 <b>내가 설정한 키</b>로 동작하며, 편집창 상단 각 아이콘 아래에서도 항상 현재 단축키를 확인할 수 있습니다.<br/>
              (처음 기본값으로 되돌리려면 <b>[설정] → [🔄 단축키 초기화]</b>를 누르세요.)
            </div>

            <table>
              <tr><th style="width:26%">기능</th><th style="width:24%">현재 내 단축키</th><th style="width:22%">초기 기본값</th><th>설명</th></tr>
              <tr><td>직접지정 캡처</td><td>{_k(hk_rect_cap)}</td><td>Ctrl+Shift+1</td><td>전역 (어느 창에서나)</td></tr>
              <tr><td>자유형 투명 캡처</td><td>{_k(hk_free_cap)}</td><td>Ctrl+Shift+2</td><td>전역 (어느 창에서나)</td></tr>
              <tr><td>최근 캡처 / 편집창</td><td>{_k(hk_hist_cap)}</td><td>Ctrl+Shift+3</td><td>전역 (어느 창에서나)</td></tr>
              <tr><td>사각형 / 원형 / 화살표</td><td>{_k(hk_rect)} / {_k(hk_circle)} / {_k(hk_arrow)}</td><td>R / O / A</td><td>Shift: 정형/직선</td></tr>
              <tr><td>펜 / 형광펜</td><td>{_k(hk_pen)} / {_k(hk_hl)}</td><td>P / H</td><td>Shift: 직선</td></tr>
              <tr><td>텍스트 / 지우개</td><td>{_k(hk_text)} / {_k(hk_eraser)}</td><td>T / E</td><td>인라인 입력 / 객체 삭제</td></tr>
              <tr><td>모자이크 / 블러</td><td>{_k(hk_mosaic)} / {_k(hk_blur)}</td><td>M / B</td><td>사각·원형 + Shift 정형</td></tr>
              <tr><td>즉시 자르기 / 선택</td><td>{_k(hk_crop)} / {_k(hk_select)}</td><td>C / V</td><td>Shift: 1:1 정사각형 자르기</td></tr>
              <tr><td>실행 취소 / 다시 실행</td><td>{_k(hk_undo)} / {_k(hk_redo)}</td><td>Ctrl+Z / Ctrl+Y</td><td>모든 편집 되돌리기</td></tr>
              <tr><td>복사 / 저장 / 붙여넣기</td><td>{_k(hk_copy)} / {_k(hk_save)} / {_k(hk_paste)}</td><td>Ctrl+C / S / V</td><td>공유 및 사진 합성</td></tr>
              <tr><td>굵기 조절 / 확대·축소</td><td>{_k('Alt+휠')} / {_k('Ctrl+휠')}</td><td>고정</td><td>마우스 휠 빠른 조작</td></tr>
              <tr><td>초보자 매뉴얼 열기</td><td>{_k('F1')}</td><td>고정</td><td>언제든 도움말 확인</td></tr>
            </table>

            <div class="green">
              <b>💡 단축키를 내 입맛대로 바꾸는 2가지 방법 (자동 스위칭 &amp; 자동 정렬!)</b><br/>
              1) 편집창 상단 도구 아이콘 위에서 <b>마우스 오른쪽 클릭</b> → 바로 단축키 변경!<br/>
              2) 상단 <b>[설정]</b> 창에서 모든 전역·도구·동작 단축키를 한 번에 변경하거나 <b>[🔄 단축키 초기화]</b> 가능!<br/>
              • <b>중복 자동 스위칭</b>: 이미 다른 메뉴가 쓰는 단축키를 지정하면 두 메뉴의 단축키가 자동으로 서로 바뀝니다.<br/>
              • <b>자동 정렬</b>: 단축키를 지정하면 상단 도구 메뉴가 <b>번호(0~9) → 알파벳(A~Z) 순</b>으로 자동 정렬됩니다.
            </div>

            <h2>💾 자동 저장 &amp; 다른 PC로 내 설정 그대로 옮기기</h2>
            <ul>
              <li>굵기·투명도·색상·모자이크 모양·메뉴 크기·텍스트 스타일은 <b>변경 즉시 자동 저장</b>되므로 따로 저장 버튼을 누를 필요가 없습니다.</li>
              <li><b>[설정] → [저장 / 백업 / 초기화]</b> 탭에서 JSON으로 백업/복원하거나, <b>[📦 내 설정 포함 설치 파일(.exe) 만들기]</b>를 누르면 <b>내 단축키와 모든 설정이 담긴 설치 EXE</b>가 만들어져 다른 PC에서도 설치와 동시에 똑같은 환경으로 바로 사용할 수 있습니다.</li>
            </ul>
            """,
        ),
    ]


class ManualDialog(QDialog):
    """Beginner-friendly interactive visual guide built right into Capture Studio Lite."""

    def __init__(self, parent=None, initial_tab: int = 0, storage=None):
        super().__init__(parent)
        self.sections = build_manual_sections(storage=storage)
        self.setWindowTitle("Capture Studio Lite - 초보자 사용 매뉴얼")
        self.setWindowIcon(get_icon("help", "#2563EB", 28))
        self.resize(880, 640)
        self.setStyleSheet(
            """
            QDialog { background-color: #F8FAFC; color: #0F172A; }
            QListWidget {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 8px;
                padding: 6px;
                font-family: '맑은 고딕';
                font-size: 13px;
                color: #334155;
                outline: none;
            }
            QListWidget::item {
                padding: 12px 10px;
                margin: 2px 0;
                border-radius: 6px;
            }
            QListWidget::item:hover { background-color: #F1F5F9; color: #0F172A; }
            QListWidget::item:selected {
                background-color: #EFF6FF;
                color: #1D4ED8;
                font-weight: bold;
                border: 1px solid #93C5FD;
            }
            QTextBrowser {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 8px;
                padding: 12px 16px;
            }
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 7px 18px;
                font-family: '맑은 고딕';
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        header = QLabel("📖 Capture Studio Lite 초보자 가이드 — 왼쪽 목차를 눌러 원하는 기능을 쉽게 확인하세요.")
        header.setStyleSheet("color: #1E3A8A; font-family: '맑은 고딕'; font-size: 13px; font-weight: bold; padding: 2px 4px;")
        root.addWidget(header)

        body = QHBoxLayout()
        body.setSpacing(12)

        self.nav = QListWidget()
        self.nav.setFixedWidth(196)
        for title, _ in self.sections:
            self.nav.addItem(QListWidgetItem(title))
        self.nav.currentRowChanged.connect(self._on_section_changed)
        body.addWidget(self.nav)

        self.viewer = QTextBrowser()
        self.viewer.setOpenExternalLinks(True)
        body.addWidget(self.viewer, 1)
        root.addLayout(body, 1)

        footer = QHBoxLayout()
        hint = QLabel("팁: 단축키는 자유롭게 바꿀 수 있으며, 편집창 상단 각 아이콘 아래에서 현재 단축키를 바로 확인할 수 있습니다. (F1: 매뉴얼)")
        hint.setStyleSheet("color: #64748B; font-family: '맑은 고딕'; font-size: 11px;")
        footer.addWidget(hint)
        footer.addStretch()

        prev_btn = QPushButton("◀ 이전")
        prev_btn.setStyleSheet("background-color: #E2E8F0; color: #1E293B;")
        prev_btn.clicked.connect(lambda: self.nav.setCurrentRow(max(0, self.nav.currentRow() - 1)))
        next_btn = QPushButton("다음 ▶")
        next_btn.setStyleSheet("background-color: #E2E8F0; color: #1E293B;")
        next_btn.clicked.connect(lambda: self.nav.setCurrentRow(min(len(self.sections) - 1, self.nav.currentRow() + 1)))
        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.accept)

        footer.addWidget(prev_btn)
        footer.addWidget(next_btn)
        footer.addWidget(close_btn)
        root.addLayout(footer)

        self.nav.setCurrentRow(max(0, min(len(self.sections) - 1, initial_tab)))

    def _on_section_changed(self, row: int):
        if 0 <= row < len(self.sections):
            self.viewer.setHtml(self.sections[row][1])
            self.viewer.verticalScrollBar().setValue(0)
