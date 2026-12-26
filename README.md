# ACT 사전 과제 분석 소스코드

- `analysis/solve.py`는 생산 차질의 영향을 계산하고 대응 후보를 비교합니다.
- `analysis/decision_checks.py`는 추천안의 비교 근거와 주문별 피해 경로를 검산합니다.

## 재현 방법

1. 사전 과제에서 제공된 `candidate/`의 `engine.py`와 `data/`를 아래 구조에 맞게 배치합니다.

   ```text
   analysis/
   ├── solve.py
   ├── decision_checks.py
   └── candidate/
       ├── engine.py
       └── data/
   ```

2. 저장소 루트에서 Python 3.10 이상으로 실행합니다. Python 표준 라이브러리를 사용합니다.

   ```sh
   python3 analysis/solve.py
   python3 analysis/decision_checks.py
   ```

   Windows에서는 `python3` 대신 `py -3`를 사용할 수 있습니다.

3. `analysis/`에 시나리오 비교, 평가 후보, 주차별 납품, 영향 주문, 피해 경로, 대응 검산 및 추적 CSV가 생성됩니다. 대표 결과는 `analysis/scenario_comparison.csv`에서 확인할 수 있습니다.
