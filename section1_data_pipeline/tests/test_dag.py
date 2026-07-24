"""Structural checks on the Airflow DAG.

A broken DAG file does not fail loudly -- Airflow reports an import error in the
UI and the DAG simply never runs, which is easy to miss until an hourly batch
has silently not happened. These tests catch that in CI instead.

Airflow is a runtime dependency of the orchestration layer, not of the pipeline
package, so it is deliberately absent from the unit-test image. `importorskip`
makes these skip there and run in the job that does install it -- see
.github/workflows/tests.yml.
"""

from pathlib import Path

import pytest

pytest.importorskip("airflow", reason="Airflow is only installed in the DAG-check CI job")

from airflow.models import DagBag  # noqa: E402

DAGS_DIR = Path(__file__).resolve().parents[1] / "dags"
DAG_ID = "membership_applications"


@pytest.fixture(scope="module")
def dagbag():
    return DagBag(dag_folder=str(DAGS_DIR), include_examples=False)


def test_dag_file_imports_without_error(dagbag):
    """The check that matters: a syntax error or bad import here would leave
    Airflow with no DAG and no obvious failure."""
    assert dagbag.import_errors == {}, f"DAG import failed: {dagbag.import_errors}"


def test_dag_is_registered(dagbag):
    assert DAG_ID in dagbag.dags


def test_task_ids_and_dependency_order(dagbag):
    """Archiving must come last: it is the commit point that consumes the
    inputs, and it may only run once the outputs are written and reconciled."""
    dag = dagbag.dags[DAG_ID]
    assert set(dag.task_ids) == {"discover", "process", "reconcile", "archive"}

    def downstream(task_id):
        return set(dag.get_task(task_id).downstream_task_ids)

    assert downstream("discover") == {"process"}
    assert downstream("process") == {"reconcile"}
    assert downstream("reconcile") == {"archive"}
    assert downstream("archive") == set()


def test_schedule_and_concurrency(dagbag):
    """`max_active_runs=1` is load-bearing: two concurrent runs would race the
    same drop folder and the same ledger file."""
    dag = dagbag.dags[DAG_ID]
    assert dag.schedule_interval == "@hourly"
    assert dag.max_active_runs == 1
    assert dag.catchup is False


def test_no_cycles(dagbag):
    dagbag.dags[DAG_ID].validate()
