"""13F 기관 공시만 따로 받기 (inst13f 워크플로, 하루 1회). 대시보드 정기 실행 시간을 늘리지 않으려고 분리.
결과는 state/inst13f*.json 에 저장되고, 다음 대시보드 실행이 읽어 '13F 기관' 탭을 만든다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data_13f  # noqa: E402

if __name__ == "__main__":
    data_13f.collect_inst(int(os.environ.get("INST13F_BUDGET", "250")))
