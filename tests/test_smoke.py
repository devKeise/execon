"""
Testes de fumaça (smoke tests) do ExeCon.

Verificam que:
    - Todos os módulos Python importam sem erro (sem display, sem DB)
    - O entrypoint main.py inicia sem crash imediato
    - O app encerra quando o processo é terminado (sem deadlock)

Os testes de GUI (que instanciam janelas) são marcados com @pytest.mark.gui
e são auto-pulados em ambientes sem display (CI headless Linux).

Execução:
    pytest tests/test_smoke.py -v                   # imports + subprocess
    pytest tests/test_smoke.py -v --run-gui         # inclui testes de janela
"""

import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

import pytest

# Caminho raiz do projeto
_ROOT = Path(__file__).parent.parent
_SRC  = _ROOT / 'src'


# ==============================================================================
# TestImportacaoModulos — importação sem display, sem banco
# ==============================================================================

class TestImportacaoModulos(unittest.TestCase):
    """
    Cada módulo é importado em um subprocesso isolado para evitar contaminação
    entre testes e garantir que as importações funcionam em ambiente limpo.
    """

    def _importar(self, modulo):
        result = subprocess.run(
            [sys.executable, '-c',
             f'import sys; sys.path.insert(0, r"{_SRC}"); import {modulo}; print("OK")'],
            capture_output=True, text=True, timeout=15,
            cwd=str(_ROOT),
        )
        return result

    def test_importa_loader(self):
        r = self._importar('loader')
        self.assertEqual(r.returncode, 0, f'loader falhou:\n{r.stderr}')

    def test_importa_profiles(self):
        r = self._importar('profiles')
        self.assertEqual(r.returncode, 0, f'profiles falhou:\n{r.stderr}')

    def test_importa_settings(self):
        r = self._importar('settings')
        self.assertEqual(r.returncode, 0, f'settings falhou:\n{r.stderr}')

    def test_importa_credentials(self):
        r = self._importar('credentials')
        self.assertEqual(r.returncode, 0, f'credentials falhou:\n{r.stderr}')

    def test_importa_extrator(self):
        r = self._importar('extrator')
        self.assertEqual(r.returncode, 0, f'extrator falhou:\n{r.stderr}')

    def test_importa_script_runner(self):
        r = self._importar('script_runner')
        self.assertEqual(r.returncode, 0, f'script_runner falhou:\n{r.stderr}')

    def test_importa_connectors(self):
        r = self._importar('connectors')
        self.assertEqual(r.returncode, 0, f'connectors falhou:\n{r.stderr}')

    def test_importa_logger(self):
        r = self._importar('logger')
        self.assertEqual(r.returncode, 0, f'logger falhou:\n{r.stderr}')

    def test_todos_modulos_de_uma_vez(self):
        """Importação em cadeia — detecta conflitos entre módulos."""
        modulos = 'loader, profiles, settings, credentials, extrator, script_runner, connectors'
        result = subprocess.run(
            [sys.executable, '-c',
             f'import sys; sys.path.insert(0, r"{_SRC}"); import {modulos}; print("OK")'],
            capture_output=True, text=True, timeout=20,
            cwd=str(_ROOT),
        )
        self.assertEqual(result.returncode, 0,
                         f'Importação encadeada falhou:\n{result.stderr}')
        self.assertIn('OK', result.stdout)


# ==============================================================================
# TestAppIniciaSemCrash — subprocesso com janela real
# ==============================================================================

@pytest.mark.gui
@pytest.mark.smoke
class TestAppIniciaSemCrash(unittest.TestCase):
    """
    Inicia o app como subprocesso e verifica que ele não crasha nos primeiros
    segundos. Requer display gráfico (pulado automaticamente em CI headless).
    """

    _TIMEOUT_STARTUP = 5   # segundos para considerar o app "estável"
    _TIMEOUT_KILL    = 3   # segundos para encerramento após terminate()

    def test_app_inicia_e_nao_crasha(self):
        proc = subprocess.Popen(
            [sys.executable, str(_SRC / 'main.py')],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(_ROOT),
        )
        try:
            proc.wait(timeout=self._TIMEOUT_STARTUP)
            stdout, stderr = proc.communicate()
            self.fail(
                f'App encerrou antes do esperado (código {proc.returncode}).\n'
                f'stderr: {stderr.decode(errors="replace")[:500]}'
            )
        except subprocess.TimeoutExpired:
            # App ainda rodando após N segundos = não crashou na inicialização
            pass
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=self._TIMEOUT_KILL)
            except subprocess.TimeoutExpired:
                proc.kill()

    def test_app_encerra_sem_deadlock(self):
        """SIGTERM deve encerrar o app limpo, sem deadlock."""
        proc = subprocess.Popen(
            [sys.executable, str(_SRC / 'main.py')],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(_ROOT),
        )
        time.sleep(2)  # deixa inicializar
        proc.terminate()
        try:
            proc.wait(timeout=self._TIMEOUT_KILL)
        except subprocess.TimeoutExpired:
            proc.kill()
            self.fail('App não encerrou após SIGTERM (possível deadlock de thread)')


# ==============================================================================
# TestExeCongelado — verifica o .exe gerado pelo PyInstaller
# ==============================================================================

@pytest.mark.smoke
class TestExeCongelado(unittest.TestCase):
    """
    Testa o executável gerado por build.bat (dist/ExeCon.exe).
    Pulado automaticamente se o .exe não existir ou se não estivermos no Windows.
    """

    _EXE_PATH = _ROOT / 'dist' / 'ExeCon.exe'

    def setUp(self):
        if os.name != 'nt':
            self.skipTest('Teste de .exe requer Windows para executar o binário.')
        if not self._EXE_PATH.exists():
            self.skipTest(
                f'.exe não encontrado em {self._EXE_PATH}. '
                'Execute build.bat primeiro.'
            )

    @pytest.mark.gui
    def test_exe_inicia_sem_crash(self):
        proc = subprocess.Popen(
            [str(self._EXE_PATH)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            proc.wait(timeout=8)
            _, stderr = proc.communicate()
            self.fail(
                f'ExeCon.exe encerrou antes do esperado (código {proc.returncode}).\n'
                f'stderr: {stderr.decode(errors="replace")[:500]}'
            )
        except subprocess.TimeoutExpired:
            pass
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == '__main__':
    unittest.main()
