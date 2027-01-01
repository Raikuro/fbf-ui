"""Study files that use every setting of a study between them."""

STUDY_YAMLS = (
    """\
metadata: {name: Equity grid, description: A grid, version: '1'}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.4, 0.6]}
withdrawal_policy: {type: ConstantWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Explicit allocations}
allocation_policy:
  type: BuyAndHoldAllocationPolicy
  allocations: {stocks: 0.6, bonds: 0.4}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Glidepath axes}
allocation_policy:
  type: GlidepathAllocationPolicy
  start_equity: [0.3, 0.4]
  end_equity: [0.7, 0.8]
  slope: [0.1]
  mode: [linear, exponential]
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Explicit configurations}
allocation_policy:
  type: GlidepathAllocationPolicy
  configurations:
    - {type: ConstantAllocationPolicy, equity_allocation: 0.6}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Experiments}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy}
experiments:
  - {id: low, withdrawal_rate: 0.03, final_value_target: 100000}
  - {id: high, withdrawal_rate: 0.05, final_value_target: 200000}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Targets and frequency, description: Annual withdrawals}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy:
  type: FixedRealWithdrawalPolicy
  withdrawal_rate: [0.04]
  frequency: annual
cohorts: {horizon_years: [30]}
final_value_target: [100000, 200000]
expense_ratio: 0.005
""",
    """\
metadata: {name: Contributions}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
omy:
  contribution_amount: 100
  equity_weight: 0.6
  bond_weight: 0.4
  original_initial_wealth: 1000
  duration_months: 12
social_security: {monthly_amount: 1500, start_year: 67}
""",
    """\
metadata: {name: Debt}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: Part52WithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
debt:
  interest_rate: 0.025
  borrow_pct: 0.4
  drawdown_threshold: 0.2
  ltv_limit: 0.7
  ltv_enforcement: false
  ltv_is_failure: false
  repays: false
  interest_rate_is_real: true
""",
    """\
metadata: {name: Debt with a variable rate}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: Part49WithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
debt:
  loan_draw_rate: 0.03
  variable_rate: {reference: federal_funds, spread: 0.01, inflation_adjustment: 0.02}
""",
    """\
metadata: {name: Debt lists}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: Part52WithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
debt:
  interest_rate: [0.02, 0.03]
  borrow_pct: [0.2, 0.4]
  drawdown_threshold: [0.1, 0.2]
""",
    """\
metadata: {name: Debt on track}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: Part52WithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
debt:
  interest_rate: 0.03
  on_track: {portfolio_return: 0.05, loan_rate: 0.03, final_value_target: 100000}
""",
    """\
metadata: {name: Projected}
dataset:
  historical_data_cutoff: '2020-12-31'
  projection:
    end_date: '2050-12-31'
    phase_months: 60
    equity: {annual_real_return: 0.05, annual_real_return_after: 0.03}
    bonds: {annual_real_return: 0.02, annual_real_return_after: 0.01}
    inflation: {mode: constant, annual_rate: 0.025}
    ffr: {policy: constant_rate, constant_rate: 0.03}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts:
  horizon_years: [35]
  cohort_horizon_years: 10
  start_date: '2000-01-01'
  end_date: '2020-01-01'
""",
    """\
metadata: {name: Loans to invest}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [1.2, 1.5]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
loans:
  - {amount: 0.3, interest_rate: 0.025, interest_rate_is_real: true, repayment: instalments,
     term_years: 30, ltv_enforcement: false, ltv_is_failure: false}
  - {amount: 0.2, interest_rate: 0.04, repayment: at_end,
     ltv_enforcement: true, ltv_is_failure: false, ltv_limit: 0.5}
""",
    """\
metadata: {name: Loans with a variable rate}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [1.2, 1.5]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
loans:
  - {amount: 0.3, variable_rate: {reference: federal_funds, spread: 0.01}, repayment: instalments,
     term_years: 30, review_months: 12, ltv_enforcement: false, ltv_is_failure: false}
  - {amount: 0.2, interest_rate: 0.04, repayment: at_end,
     ltv_enforcement: true, ltv_is_failure: false, ltv_limit: 0.5}
""",
)
