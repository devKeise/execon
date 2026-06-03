"""
Testes de padrões de threading usados no ExeCon.

O app usa o padrão Queue + after() para comunicação entre threads:
    - Worker thread coloca resultados/logs em uma Queue
    - Main thread consome a Queue via root.after(100, _poll_queue)
    - Sentinel '__DONE__' sinaliza fim do worker

Estes testes verificam o padrão isolado (sem tkinter), garantindo que:
    - Workers entregam resultados corretamente
    - Erros são propagados via Queue sem levantamento de exceção na thread
    - O sentinel não descarta mensagens anteriores
    - Múltiplos workers não corromem a fila compartilhada

Execução:
    pytest tests/test_threading.py -v
"""

import queue
import sys
import threading
import time
import unittest

import pytest

# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

SENTINEL = '__DONE__'


def _drain(q, timeout=2.0):
    """Drena todos os itens de uma Queue até queue.Empty (com timeout inicial)."""
    items = []
    try:
        while True:
            items.append(q.get(timeout=timeout))
            timeout = 0.2
    except queue.Empty:
        pass
    return items


def _drain_ate_sentinel(q, timeout=2.0):
    """Coleta itens até encontrar o SENTINEL; retorna lista sem o sentinel."""
    items = []
    while True:
        item = q.get(timeout=timeout)
        if item == SENTINEL:
            break
        items.append(item)
    return items


# ==============================================================================
# TestQueueWorkerBasico
# ==============================================================================

class TestQueueWorkerBasico(unittest.TestCase):

    def test_worker_entrega_resultado(self):
        q = queue.Queue()

        def worker():
            q.put(('ok', 42))

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=2)
        kind, val = q.get(timeout=1)
        self.assertEqual(kind, 'ok')
        self.assertEqual(val, 42)

    def test_worker_propaga_erro_via_fila(self):
        """Exceções devem ser capturadas pelo worker e colocadas na fila."""
        q = queue.Queue()

        def worker():
            try:
                raise ValueError('falha simulada')
            except Exception as e:
                q.put(('error', str(e)))

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=2)
        kind, msg = q.get(timeout=1)
        self.assertEqual(kind, 'error')
        self.assertIn('falha simulada', msg)

    def test_worker_multiplas_mensagens(self):
        q = queue.Queue()

        def worker():
            for i in range(5):
                q.put(f'msg_{i}')

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=2)
        msgs = _drain(q)
        self.assertEqual(msgs, [f'msg_{i}' for i in range(5)])

    def test_worker_retorna_lista_vazia_sem_dados(self):
        q = queue.Queue()

        def worker():
            resultados = []
            q.put(('ok', resultados))

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=2)
        kind, val = q.get(timeout=1)
        self.assertEqual(kind, 'ok')
        self.assertEqual(val, [])


# ==============================================================================
# TestSentinelPattern — padrão __DONE__ usado em _poll_queue do app.py
# ==============================================================================

class TestSentinelPattern(unittest.TestCase):

    def test_sentinel_e_ultimo_item(self):
        """O sentinel deve ser colocado após todas as mensagens de log."""
        q = queue.Queue()
        logs_esperados = ['Iniciando...', 'Processando 50%', 'Concluído']

        def worker():
            for msg in logs_esperados:
                q.put(msg)
            q.put(SENTINEL)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=2)

        recebidos = _drain_ate_sentinel(q)
        self.assertEqual(recebidos, logs_esperados)

    def test_sentinel_nao_descarta_mensagens(self):
        """Mesmo com muitas mensagens, nenhuma deve ser perdida antes do sentinel."""
        q = queue.Queue()
        n = 100

        def worker():
            for i in range(n):
                q.put(i)
            q.put(SENTINEL)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=5)

        recebidos = _drain_ate_sentinel(q)
        self.assertEqual(len(recebidos), n)
        self.assertEqual(recebidos, list(range(n)))

    def test_sentinel_com_erro_intermediario(self):
        """Worker que falha ainda deve colocar o sentinel para desbloquear o consumer."""
        q = queue.Queue()

        def worker():
            try:
                q.put('iniciando')
                raise RuntimeError('crash inesperado')
            except Exception as e:
                q.put(f'ERRO: {e}')
            finally:
                q.put(SENTINEL)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=2)

        msgs = _drain_ate_sentinel(q)
        self.assertIn('iniciando', msgs)
        self.assertTrue(any('ERRO' in m for m in msgs))


# ==============================================================================
# TestConcorrencia — múltiplas threads na mesma fila
# ==============================================================================

@pytest.mark.threading
class TestConcorrencia(unittest.TestCase):

    def test_multiplos_workers_fila_compartilhada(self):
        """N threads produzindo; consumer deve receber todos os itens."""
        q = queue.Queue()
        n_workers = 5
        msgs_por_worker = 10
        total_esperado = n_workers * msgs_por_worker
        sentinels_recebidos = []

        def worker(worker_id):
            for i in range(msgs_por_worker):
                q.put(f'w{worker_id}_msg{i}')
            q.put(SENTINEL)

        threads = [
            threading.Thread(target=worker, args=(i,), daemon=True)
            for i in range(n_workers)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)

        todos = _drain(q)
        sentinels = [x for x in todos if x == SENTINEL]
        msgs = [x for x in todos if x != SENTINEL]

        self.assertEqual(len(sentinels), n_workers)
        self.assertEqual(len(msgs), total_esperado)

    def test_thread_nao_bloqueia_main_se_queue_vazia(self):
        """get_nowait deve retornar Empty imediatamente se a fila estiver vazia."""
        q = queue.Queue()
        with self.assertRaises(queue.Empty):
            q.get_nowait()

    def test_timeout_em_queue_vazia(self):
        """get com timeout deve levantar Empty se nenhum item chegar."""
        q = queue.Queue()
        inicio = time.monotonic()
        with self.assertRaises(queue.Empty):
            q.get(timeout=0.1)
        elapsed = time.monotonic() - inicio
        self.assertGreaterEqual(elapsed, 0.1)


# ==============================================================================
# TestLogQueueCallbackPattern — simula o padrão _callback + after() do app
# ==============================================================================

class TestLogQueueCallbackPattern(unittest.TestCase):
    """
    Simula o padrão usado em app.py:
        Worker chama callback() → callback faz after(0, _update) → _update atualiza widget.
    Aqui, sem tkinter: callback coloca em Queue; main thread lê da Queue.
    """

    def test_callback_propagado_via_fila(self):
        q = queue.Queue()

        def make_callback(fila):
            def callback(tabela, status, lote, total):
                fila.put({'tabela': tabela, 'status': status, 'lote': lote, 'total': total})
            return callback

        cb = make_callback(q)

        def worker():
            cb('tab_01', 'em_progresso', 1, 500)
            cb('tab_01', 'concluida',    1, 1000)
            q.put(SENTINEL)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=2)

        eventos = _drain_ate_sentinel(q)
        self.assertEqual(len(eventos), 2)
        self.assertEqual(eventos[-1]['status'], 'concluida')
        self.assertEqual(eventos[-1]['total'], 1000)

    def test_progresso_cumulativo_consistente(self):
        """Total de registros deve ser monotonicamente crescente."""
        q = queue.Queue()
        totais = []

        def cb(tabela, status, lote, total):
            q.put(total)

        def worker():
            for i in range(1, 6):
                cb('t', 'em_progresso', i, i * 200)
            q.put(SENTINEL)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=2)

        valores = _drain_ate_sentinel(q)
        # Verifica que os valores são crescentes
        self.assertEqual(valores, sorted(valores))
        self.assertEqual(valores[-1], 1000)


if __name__ == '__main__':
    unittest.main()
