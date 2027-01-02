// A Nota na tela e a emissão: ler, Emitir assinado pelo aparelho (#63), reler enquanto o worker fala com a SEFAZ e,
// quando a seguradora só dá a averbação depois do CT-e, o MDF-e que sai com ela (#85).
import { useEffect, useRef, useState } from 'react';

import { chamar } from '../api';
import { assinatura } from '../aparelho';
import { Botao, Campo } from '../componentes';
import { Aviso, botoes, PassoNumerado, Placa, Texto } from '../pecas';
import { API, estadoDa, lerNota, type Agir, type Nota } from './comum';
import { DocumentosDaNota, doEstado } from './documentos';
import { baixar } from './pdfs';
import { abrirNota, guardarNota } from '../guardadas';
import { porque } from '../mensagem';

const ESPERA = 3000; // ms entre leituras enquanto a Nota está Emitindo

// aoLer recebe cada Nota que chega, para o formulário mostrar o que o servidor guardou.
export function useNota(nome: string | undefined, aoLer: (lida: Nota) => void) {
  const [nota, setNota] = useState<Nota>();
  const [erro, setErro] = useState('');
  const [saiu, setSaiu] = useState(false); // acabou de ser autorizada com a tela aberta
  const autorizados = useRef<string[]>([]); // antes deste envio: o evento (insucesso, carta de correção) também passa por Emitindo e não autoriza nada

  const agir: Agir = async (acao) => {
    setErro('');
    try {
      const lida = await acao();
      if (lida) {
        const agora = lida.documentos.filter((d) => d.situacao === 'Autorizado').map((d) => d.chave ?? d.tipo);
        if (nota?.name === lida.name && lida.situacao !== nota.situacao) setSaiu(lida.situacao === 'Autorizada' && agora.some((c) => !autorizados.current.includes(c)) && !lida.proxima_coleta && !lida.so_estadia);
        if (lida.situacao !== 'Emitindo') autorizados.current = agora;
        setNota(lida);
        aoLer(lida);
      }
    } catch (err) {
      setErro(porque(err));
    }
  };

  useEffect(() => {
    if (nome) agir(() => abrirNota(nome));
  }, [nome]);

  // A autorizada fica no aparelho, com os PDF, para abrir sem internet.
  useEffect(() => {
    if (nota && nota.situacao !== 'Emitindo') guardarNota(nota).catch(() => undefined);
  }, [nota]);

  // Enquanto o worker fala com a SEFAZ, a tela relê a Nota até a situação mudar.
  useEffect(() => {
    if (nota?.situacao !== 'Emitindo') return;
    const relogio = setTimeout(() => agir(() => lerNota(nota.name)), ESPERA);
    return () => clearTimeout(relogio);
  }, [nota]);

  const emitir = (averbacaoValeParaTodos?: boolean) =>
    agir(async () => {
      const nomeDaNota = nota!.name;
      return chamar(`${API}.emitir`, { nota: nomeDaNota, ...(averbacaoValeParaTodos === true ? { averbacao_vale_para_todos: 1 } : null) }, await assinatura('Emitir', nomeDaNota));
    });

  return { nota, erro, agir, emitir, saiu, abrir: () => setSaiu(false) };
}

/** Um número só para vários CT-e pode ser certo: a seguradora é quem sabe. O app pergunta, para nenhuma carga viajar sem averbação. */
export function PerguntaDaAverbacao({ ctes, numeros, vale, outro }: { ctes: number; numeros: number; vale: () => void; outro: () => void }) {
  const dois = ctes === 2;
  return (
    <>
      <Aviso tom="aviso" titulo={`A seguradora averbou ${dois ? 'os dois' : 'todos'}?`} texto={`São ${ctes} CT-e e você digitou ${numeros} ${numeros === 1 ? 'número' : 'números'}.`} />
      <Botao e={botoes} texto={`Sim, ${numeros === 1 ? 'um número vale' : `os ${numeros} números valem`} para ${dois ? 'os dois' : 'todos'}`} acao={vale} secundario />
      <Botao e={botoes} texto={ctes - numeros === 1 ? 'Vou digitar o outro' : 'Vou digitar os outros'} acao={outro} secundario />
    </>
  );
}

const NUMERO_DO_TESTE = '123456789';

export function Averbacao({ nota, agir }: { nota?: Nota; agir: Agir }) {
  const [digitada, setAverbacao] = useState<string>(); // a que a seguradora deu depois do CT-e (#85)
  const [perguntando, setPerguntando] = useState(false);
  if (!nota || !estadoDa(nota).esperando) return null;
  // Com um CT-e por entrega, a seguradora averba cada um: um XML e um número por CT-e.
  const ctes = nota.documentos.filter((d) => d.tipo === 'CT-e' && d.situacao === 'Autorizado');
  const varios = ctes.length > 1;
  const doContratante = nota.seguro_responsavel === '2';
  const averbacao = digitada ?? String(nota.averbacao ?? ''); // na segunda coleta, o número da primeira já está na Nota
  const numeros = new Set(averbacao.split(/[\n,;]/).map((a) => a.trim()).filter(Boolean)).size;
  const presa = nota.pendencias.join('; '); // outra viagem aberta com a mesma placa: o MDF-e não sairia
  const completar = (valeParaTodos?: boolean) =>
    agir(async () => chamar(`${API}.completar_averbacao`, { nota: nota.name, averbacao, ...(valeParaTodos ? { vale_para_todos: 1 } : null) }, await assinatura('Emitir', nota.name)));
  return (
    <Placa>
      <DocumentosDaNota nota={nota} />
      <Texto>{`Quem dá ${varios ? 'os números da averbação' : 'o número da averbação'} é a seguradora da carga, depois que recebe ${varios ? 'cada CT-e. Eles não vêm' : 'o CT-e. Ele não vem'} na nota da carga (DANFE). O caminhão só sai com o MDF-e.`}</Texto>
      <PassoNumerado numero={1} titulo={`Mande o XML ${varios ? 'de cada' : 'do'} CT-e para ${doContratante ? 'quem contratou você' : 'a seguradora'}`} sub={doContratante ? 'O seguro da carga é dele: peça o número da averbação.' : 'Pode ser para ela, para o corretor ou no site que ela indicou.'}>
        {varios
          ? ctes.map((d) => <Botao key={d.chave} e={botoes} icone="download" texto={`Baixar o XML do ${doEstado(d)}`} acao={() => baixar(agir, nota.name, 'CT-e', 'xml', d.chave)} secundario />)
          : <Botao e={botoes} icone="download" texto="Baixar o XML" acao={() => baixar(agir, nota.name, 'CT-e', 'xml')} secundario />}
      </PassoNumerado>
      <PassoNumerado numero={2} titulo={varios ? 'Digite os números que ela deu' : 'Digite o número que ela deu'}>
        <Campo e={botoes} rotulo={varios ? 'Números da averbação (um por linha)' : 'Número da averbação'} valor={averbacao} ajuda={varios ? 'Cada um tem de 1 a 40 letras ou números.' : 'De 1 a 40 letras ou números.'} mudar={(v) => (setAverbacao(v), setPerguntando(false))} linhas={varios} />
        {/* Só a Nota que nasceu no Simulado: na Homologação e em Produção o número vai para a SEFAZ. */}
        {nota.marca?.startsWith('SIMULADO') && !numeros ? <Botao e={botoes} nome={`No teste, use ${NUMERO_DO_TESTE}`} texto={`No teste, use\u00a0${NUMERO_DO_TESTE}`} acao={() => setAverbacao(NUMERO_DO_TESTE)} secundario /> : null}
      </PassoNumerado>
      {presa ? <Aviso texto={`O MDF-e ainda não pode sair. Falta ${presa}.`} /> : perguntando
        ? <PerguntaDaAverbacao ctes={ctes.length} numeros={numeros} vale={() => (setPerguntando(false), completar(true))} outro={() => setPerguntando(false)} />
        : <Botao e={botoes} texto="Emitir o MDF-e" acao={() => (numeros < ctes.length ? setPerguntando(true) : completar())} ocupado={!numeros} />}
      {numeros || presa ? null : <Texto apoio>Falta o número da averbação.</Texto>}
    </Placa>
  );
}
