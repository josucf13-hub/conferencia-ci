// Nota preparada (#88). O TAC abre o link do e-mail (c), entra com o CPF, vê o que a Empresa vai acompanhar,
// muda só veículo, percurso e a conta ou o PIX em que recebe (a Empresa é avisada), aceita ou devolve com motivo, e emite com o toque em Emitir (aparelho, #63).
// A Empresa (nome) vê a situação, manda o link, cancela a que não foi emitida ou corrige a devolvida.
// API: rota.emissor.preparada (abrir, ler, aceitar, devolver, enviar, cancelar) e rota.emissor.emissao.
import { useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { chamar } from '../api';
import { assinatura } from '../aparelho';
import { Caminho } from '../cidade';
import { Botao, Campo, Opcao } from '../componentes';
import { CampoBanco } from '../lista-oficial';
import { Aviso, botoes, BotaoLink, Dados, e, LinkTexto, Placa, real, Tela, Texto, Titulo } from '../pecas';
import { porque } from '../mensagem';
import * as br from '../formatos';

const API = 'rota.emissor.preparada';
const ESPERA = 3000;
const PREPARO: Record<string, string> = {
  Preparada: 'Preparada, ainda não mandada ao TAC.',
  Enviada: 'Mandada ao TAC, esperando ele conferir.',
  Aceita: 'Aceita pelo TAC.',
  Devolvida: 'Devolvida pelo TAC.',
  Cancelada: 'Cancelada pela Empresa.',
};

type Preparada = {
  name: string;
  situacao: string;
  motivo_situacao?: string;
  mdfe_cancelado?: string | null;
  preparo: string;
  preparo_motivo?: string;
  pendencias: string[];
  empresa_nome: string;
  acompanha: string;
  sou_tac: boolean;
  veiculos?: { name: string; placa: string }[];
  veiculo?: string;
  percurso?: string;
  origem_municipio?: string;
  origem_uf?: string;
  destino_uf?: string;
  destino_municipio?: string;
  produto?: string;
  peso?: number;
  valor_frete?: number;
  ciot?: string;
  pagamento_nome?: string;
  pagamento_pix?: string;
  pagamento_banco?: string;
  pagamento_agencia?: string;
  apolice?: string;
  documentos: { tipo: string; situacao: string }[];
};

export default function NotaPreparada() {
  const { c, nome } = useLocalSearchParams<{ c?: string; nome?: string }>();
  const [nota, setNota] = useState<Preparada>();
  const [entrar, setEntrar] = useState(false);
  const [erro, setErro] = useState('');
  const [veiculo, setVeiculo] = useState('');
  const [percurso, setPercurso] = useState('');
  const [motivo, setMotivo] = useState('');
  const [conta, setConta] = useState({ pagamento_pix: '', pagamento_banco: '', pagamento_agencia: '' });

  async function agir(acao: () => Promise<Preparada | { entrar: true }>) {
    setErro('');
    try {
      const lida = await acao();
      if ('entrar' in lida) return setEntrar(true);
      setNota(lida);
      setVeiculo(lida.veiculo ?? '');
      setPercurso(lida.percurso ?? '');
      setConta({ pagamento_pix: lida.pagamento_pix ?? '', pagamento_banco: lida.pagamento_banco ?? '', pagamento_agencia: lida.pagamento_agencia ?? '' });
    } catch (falha) {
      setErro(porque(falha));
    }
  }

  const ler = (n: string) => chamar(`${API}.ler?nota=${encodeURIComponent(n)}`);

  useEffect(() => {
    if (c) agir(() => chamar(`${API}.abrir`, { codigo: c }));
    else if (nome) agir(() => ler(nome));
  }, [c, nome]);

  useEffect(() => {
    if (nota?.situacao !== 'Emitindo') return;
    const relogio = setTimeout(() => agir(() => ler(nota.name)), ESPERA);
    return () => clearTimeout(relogio);
  }, [nota]);

  if (entrar) {
    return (
      <Tela estreita>
        <Titulo>Nota preparada</Titulo>
        <Texto>Uma Empresa preparou uma nota para você emitir. Entre com o seu CPF para abrir, mesmo que a nota seja do seu CNPJ; se ainda não tem conta, o primeiro acesso começa por ali.</Texto>
        <BotaoLink href={{ pathname: '/entrar', params: { preparada: c } }} texto="Entrar com o CPF" />
      </Tela>
    );
  }
  // Sem c nem nome nada é chamado: sem este ramo a tela ficava em "Abrindo a nota..." para sempre.
  if (!c && !nome) {
    return (
      <Tela estreita>
        <Titulo>Nota preparada</Titulo>
        <Aviso texto="Link incompleto: abra pelo link que a Empresa mandou" />
        <LinkTexto href="/preparadas" texto="Notas preparadas" />
      </Tela>
    );
  }
  if (!nota) {
    return (
      <Tela estreita>
        {erro ? <Aviso texto={erro} /> : <Texto apoio>Abrindo a nota...</Texto>}
        {erro.includes('cadastro') ? <LinkTexto href="/documentos" texto="Fazer o cadastro" /> : null}
      </Tela>
    );
  }

  const n = nota.name;
  const emitida = nota.documentos.length > 0;
  const guardar = () => chamar('rota.emissor.emissao.salvar', { nota: n, veiculo, percurso, ...conta });
  const salvar = () =>
    agir(async () => {
      await guardar();
      return ler(n);
    });
  // Aceitar e Emitir relêem a Nota: o que ele mudou e não salvou se perderia.
  const guardarSeMudou = async () => {
    const naTela: Record<string, string> = { veiculo, percurso, ...conta };
    if (Object.entries(naTela).some(([campo, valor]) => valor !== (nota[campo as keyof Preparada] ?? ''))) await guardar();
  };
  const aceitar = () =>
    agir(async () => {
      await guardarSeMudou();
      return chamar(`${API}.aceitar`, { nota: n });
    });
  const emitir = () =>
    agir(async () => {
      await guardarSeMudou();
      await chamar('rota.emissor.emissao.emitir', { nota: n }, await assinatura('Emitir', n));
      return ler(n);
    });
  // Só as linhas com valor: a Nota recém-preparada ainda não tem CIOT, apólice nem conta.
  const linhas = (
    [
      ['Frete', nota.origem_municipio || nota.destino_municipio ? `${nota.origem_municipio ?? ''} para ${nota.destino_municipio ?? ''}` : ''],
      ['Carga', nota.produto ? `${nota.produto}${nota.peso ? `, ${br.peso(nota.peso)}` : ''}` : ''],
      ['Valor do frete', nota.valor_frete != null ? real(nota.valor_frete) : ''],
      ['Quem paga', nota.pagamento_nome ?? ''],
      [nota.sou_tac ? 'Você recebe em' : 'O TAC recebe em', recebe(nota)],
      ['CIOT', nota.ciot ?? ''],
      ['Apólice', nota.apolice ?? ''],
      ['Situação', nota.mdfe_cancelado ?? nota.motivo_situacao ?? nota.situacao],
    ] as [string, string][]
  ).filter(([, valor]) => valor);

  return (
    <Tela estreita>
      <Titulo>Nota preparada</Titulo>
      <Texto>{`De ${nota.empresa_nome}. ${PREPARO[nota.preparo] ?? nota.preparo}`}</Texto>
      {nota.preparo_motivo ? <Texto>{`Motivo da devolução: ${nota.preparo_motivo}`}</Texto> : null}
      {nota.sou_tac ? <Texto apoio>{nota.acompanha}</Texto> : null}

      <Placa>
        <Dados linhas={linhas} />
      </Placa>
      {nota.pendencias.length ? (
        <Placa>
          <Texto>Antes de emitir, falta:</Texto>
          {nota.pendencias.map((p) => <Texto key={p}>{`• ${p}`}</Texto>)}
        </Placa>
      ) : null}

      {nota.sou_tac && !emitida && ['Enviada', 'Aceita'].includes(nota.preparo) ? (
        <Placa>
          <Texto apoio>Você muda só o veículo, o percurso e a conta ou o PIX em que recebe (a Empresa é avisada). Se o valor, o CIOT ou quem paga estiver errado, devolva com o motivo.</Texto>
          {nota.veiculos?.length ? (
            <View role="radiogroup" aria-label="Veículo" style={e.pilha}>
              {nota.veiculos.map((v) => (
                <Opcao key={v.name} e={botoes} texto={br.placa(v.placa)} marcada={veiculo === v.name} aoEscolher={() => setVeiculo(v.name)} />
              ))}
            </View>
          ) : null}
          <Caminho e={botoes} origem={nota.origem_uf} destino={nota.destino_uf} valor={percurso} mudar={setPercurso} />
          <Campo e={botoes} rotulo="Chave PIX onde você recebe" valor={conta.pagamento_pix} mudar={(v) => setConta({ ...conta, pagamento_pix: v })} />
          <CampoBanco e={botoes} rotulo="Banco onde você recebe (nome ou número)" valor={conta.pagamento_banco} mudar={(v) => setConta({ ...conta, pagamento_banco: v })} />
          <Campo e={botoes} rotulo="Agência" keyboardType="number-pad" valor={conta.pagamento_agencia} mudar={(v) => setConta({ ...conta, pagamento_agencia: v })} />
          {nota.preparo === 'Enviada' ? (
            <Botao e={botoes} texto="Aceitar" acao={aceitar} />
          ) : !nota.pendencias.length ? (
            <Botao e={botoes} texto="Emitir" acao={emitir} />
          ) : null}
          <Botao e={botoes} texto="Salvar veículo, percurso e conta" acao={salvar} secundario />
          <Campo e={botoes} rotulo="O que está errado" valor={motivo} mudar={setMotivo} autoCapitalize="sentences" />
          <Botao e={botoes} texto="Devolver à Empresa" acao={() => agir(() => chamar(`${API}.devolver`, { nota: n, motivo }))} secundario />
        </Placa>
      ) : null}

      {!nota.sou_tac ? (
        <Placa>
          {['Preparada', 'Devolvida'].includes(nota.preparo) ? (
            <>
              <Botao e={botoes} texto={nota.preparo === 'Devolvida' ? 'Mandar de novo ao TAC' : 'Mandar o link ao TAC'} acao={() => agir(() => chamar(`${API}.enviar`, { nota: n }))} />
              <LinkTexto href={{ pathname: '/nota', params: { nome: n } }} texto="Corrigir a nota" />
            </>
          ) : null}
          {!emitida && nota.preparo !== 'Cancelada' ? (
            <Botao e={botoes} texto="Cancelar esta Nota preparada" acao={() => agir(() => chamar(`${API}.cancelar`, { nota: n }))} secundario />
          ) : null}
        </Placa>
      ) : null}
      {emitida ? <LinkTexto href={{ pathname: '/nota', params: { nome: n } }} texto="Situação, DACTE, DAMDFE e XML" /> : null}
      <Aviso texto={erro} />
    </Tela>
  );
}

// Como no MDF-e (dfe.py, infBanc): com PIX vai o PIX; sem ele, banco e agência.
function recebe(n: Preparada) {
  if (n.pagamento_pix) return `PIX ${br.pix(n.pagamento_pix)}`;
  return n.pagamento_banco ? `banco ${n.pagamento_banco}, agência ${n.pagamento_agencia ?? ''}` : '';
}
