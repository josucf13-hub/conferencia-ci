// Os eventos depois de emitir (#60): Descarreguei (encerrar o MDF-e), Cancelar, Incluir condutor, Carta de correção
// e Insucesso na entrega (#111), assinados pelo aparelho como o Emitir.
import { useState, type ReactNode } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../api';
import { assinatura } from '../aparelho';
import { CampoCidade } from '../cidade';
import { Botao, Campo, Escolha } from '../componentes';
import type { NomeIcone } from '../icones';
import { Aviso, e as p, dataHora, LinhaLink, Segurar } from '../pecas';
import { Correcao } from './correcao';
import { condutoresIncluidos } from './documentos';
import { CANCELAR_INSUCESSO, CancelarInsucesso, deQuem, INSUCESSO, Insucesso } from './insucesso';
import { estadoDa, EVENTOS, Placa, useEstilos, type Agir, type Linha, type Nota } from './comum';

// As ações depois de emitir que pedem dados; o Descarreguei (encerrar o MDF-e) vai direto.
const ACOES: Record<'Carta de correção' | 'Incluir condutor' | 'Cancelar', { metodo: string; campos: Linha[]; enviar: string; aviso?: string; icone: NomeIcone; sub?: string }> = {
  'Carta de correção': {
    metodo: 'corrigir', enviar: 'Enviar a carta de correção', icone: 'file-pen', sub: 'Corrige texto do CT-e',
    campos: [['valor', 'Como é o certo']],
    aviso: 'A carta de correção não muda valores, quantidade e impostos, quem é o emitente, o tomador, o remetente ou o destinatário, nem a data de emissão ou de saída (Convênio SINIEF 06/89, art. 58-B). Depois da carta de correção, esta Nota não pode mais ser cancelada.',
  },
  'Incluir condutor': {
    metodo: 'incluir_condutor', enviar: 'Incluir o condutor', icone: 'user', sub: 'Outro motorista no MDF-e',
    campos: [['nome', 'Nome do condutor'], ['cpf', 'CPF do condutor']],
  },
  Cancelar: {
    metodo: 'cancelar', enviar: 'Confirmar o cancelamento', icone: 'ban',
    campos: [['justificativa', 'Motivo do cancelamento (15 letras ou mais)']],
  },
};
// Começada a viagem, não há cancelamento, só encerramento onde o caminhão parou (#60).
const VIAGEM_INICIADA =
  'Com a viagem começada, a lei não deixa cancelar o CT-e nem o MDF-e, mesmo dentro do prazo (Ajuste SINIEF 09/07, cláusula décima quarta; Ajuste SINIEF 21/10, cláusula décima terceira). Encerre o MDF-e no município onde o caminhão parou.';
// Os códigos de rota.emissor.nfse.MOTIVOS, que o leiaute da NFS-e exige.
const MOTIVOS_DA_NFSE = { 1: 'A nota saiu com erro', 2: 'O frete não aconteceu', 9: 'Outro motivo' };
// Os motivos prontos do CT-e e do MDF-e: a SEFAZ pede de 15 a 255 letras. O vazio abre o campo para escrever outro.
// O que a carta de correção costuma corrigir: grupo e campo do CT-e 4.00. O vazio abre os dois para escrever outro.
const CORRIGIVEIS = {
  'compl/xObs': 'Observação', 'infCarga/proPred': 'Produto da carga',
  'enderReme/xLgr': 'Rua do remetente', 'enderReme/nro': 'Número do endereço do remetente', 'enderReme/xBairro': 'Bairro do remetente',
  'enderDest/xLgr': 'Rua do destinatário', 'enderDest/nro': 'Número do endereço do destinatário', 'enderDest/xBairro': 'Bairro do destinatário',
  '': 'Outra informação',
};
const OUTRO_CAMPO: Linha[] = [['grupo', 'Grupo do CT-e (por exemplo, compl)'], ['campo', 'Campo (por exemplo, xObs)']];
const MOTIVOS = ['O frete não aconteceu', 'A nota saiu com dado errado', 'A mesma nota saiu duas vezes', 'Mudou a data ou o caminhão'];
const OPCOES_DE_MOTIVO = { ...Object.fromEntries(MOTIVOS.map((m) => [m, m])), '': 'Outro motivo' };
const PAROU: Linha[] = [['municipio', 'Cidade onde o caminhão parou']];

/**
 * Os eventos depois de emitir, em duas placas: "Já descarregou?" com o Segurar do Descarreguei e "Algo errado?" com
 * Cancelar, Incluir condutor e Carta de correção. Fica na tela da Nota, montado enquanto ela emite, para a ação
 * aberta voltar quando a resposta chegar.
 */
/** `naPlaca`: o que vai junto na placa da descarga, no Início (o trecho e o "Ainda não"). */
export function useAcoesDepoisDeEmitir(nota: Nota | undefined, agir: Agir, naPlaca?: { antes?: ReactNode; depois?: ReactNode }): { descarga: ReactNode; algoErrado: ReactNode } {
  const { e } = useEstilos();
  const [acao, setAcao] = useState(''); // a ação depois de emitir que está aberta, com os dados dela
  const [dados, setDados] = useState<Record<string, string>>({});
  const acoesDaNota = nota?.acoes ?? {};
  if (!nota || !(Object.keys(acoesDaNota).length || nota.correcao?.length)) return { descarga: null, algoErrado: null };

  const { meioCancelada } = estadoDa(nota);
  const autorizado = (tipo: string) => nota.documentos.some((d) => d.tipo === tipo && d.situacao === 'Autorizado');
  const mdfesAbertos = nota.documentos.filter((d) => d.tipo === 'MDF-e' && d.situacao === 'Autorizado');
  const pedir = (nomeDaAcao: string, metodo: string, corpo: Record<string, unknown> = {}) =>
    agir(async () => {
      const lida = await chamar(`${EVENTOS}.${metodo}`, { nota: nota.name, ...corpo }, await assinatura(nomeDaAcao, nota.name));
      setAcao('');
      return lida;
    });
  // O insucesso na entrega e o cancelamento dele (insucesso.tsx): o corpo só existe depois da foto.
  const daEntrega = ([
    [INSUCESSO, 'insucesso', Insucesso, 'Não consegui entregar', 'Registra na SEFAZ que você tentou', 'octagon-alert'],
    [CANCELAR_INSUCESSO, 'cancelar_insucesso', CancelarInsucesso, 'Cancelar o registro da entrega', 'Se você registrou por engano', 'ban'],
  ] as const).filter(([nome]) => acoesDaNota[nome]?.pode);
  const enviarDepois = (nomeDaAcao: string, metodo: string) => (corpo: () => Promise<Record<string, unknown> | undefined>) =>
    agir(async () => {
      const pronto = await corpo();
      if (!pronto) return;
      const lida = await chamar(`${EVENTOS}.${metodo}`, { nota: nota.name, ...pronto }, await assinatura(nomeDaAcao, nota.name));
      setAcao('');
      return lida;
    });
  const descarregar = () => (mdfesAbertos.length > 1 ? setAcao('Descarreguei') : pedir('Encerrar', 'encerrar'));
  const voltar = <Botao e={e} texto="Voltar" acao={() => setAcao('')} secundario />;
  const preencher = (campos: Linha[]) =>
    campos.map(([campo, rotulo]) => {
      const props = { e, rotulo, valor: dados[campo], mudar: (v: string) => setDados({ ...dados, [campo]: v }) };
      return campo === 'municipio' ? <CampoCidade key={campo} {...props} uf={dados.uf} mudar={(municipio, uf) => setDados({ ...dados, municipio, uf })}
        sugestoes={(['destino', 'origem'] as const).map((p) => ({ municipio: nota[`${p}_municipio`] as string, uf: nota[`${p}_uf`] as string, de: p === 'destino' ? 'Destino desta Nota' : 'Origem desta Nota' }))} /> : <Campo key={campo} {...props} formato={campo === 'cpf' ? 'cpf' : undefined} />;
    });

  // Escreve quem escolheu "Outro motivo"; os prontos já têm as letras que a SEFAZ pede.
  const outroMotivo = dados.justificativa !== undefined && !MOTIVOS.includes(dados.justificativa) && (!dados.codigo || dados.codigo === '9');
  const noCte = `${dados.grupo}/${dados.campo}`;
  const corrigivel = dados.grupo === undefined ? undefined : noCte in CORRIGIVEIS ? noCte : '';
  const semMotivo = acao === 'Cancelar' && (dados.justificativa ?? '').trim().length < 15;
  const daCarta = nota.acoes?.['Carta de correção']?.chaves ?? [];
  // O CT-e Simplificado não tem os grupos do remetente e do destinatário (dfe._montar_simplificado).
  const corrigiveis = nota.simplificado ? Object.fromEntries(Object.entries(CORRIGIVEIS).filter(([campo]) => !campo.startsWith('ender'))) : CORRIGIVEIS;
  const semCte = acao === 'Carta de correção' && daCarta.length > 1 && !dados.chave;
  const descarregando = acao === 'Descarreguei' || acao === 'FaltaColeta';
  const destino = mdfesAbertos.length === 1 ? nota.destino_municipio : undefined;
  const semMdfe = acoesDaNota.Encerrar?.pode ? acoesDaNota.Encerrar.sem_mdfe?.join(' e ') : undefined;
  const descarga =
    semMdfe ? (
      <Placa titulo={`Falta o MDF-e da carga para ${semMdfe}`}>
        {naPlaca?.antes ? <View style={{ marginBottom: 14 }}>{naPlaca.antes}</View> : null}
        {acao === 'SemACarga' ? (
          <View>
            <Text style={e.texto}>{`Encerrar a viagem sem a carga para ${semMdfe}? Depois disso, esta Nota não emite mais o MDF-e dela.`}</Text>
            <Botao e={e} texto="Encerrar a viagem sem ela" acao={() => pedir('Encerrar', 'encerrar', { sem_a_carga: 1 })} />
            {voltar}
          </View>
        ) : (
          <>
            <Text style={e.texto}>{`Não siga com essa carga sem o MDF-e. ${nota.nff ? 'Faça o MDF-e na Nota Fiscal Fácil.' : 'Corrija a Nota e emita de novo.'}`}</Text>
            <Botao e={e} texto="Essa carga não vai mais" acao={() => setAcao('SemACarga')} secundario />
            {naPlaca?.depois ? <View style={{ marginTop: 14 }}>{naPlaca.depois}</View> : null}
          </>
        )}
      </Placa>
    ) : autorizado('MDF-e') || descarregando ? (
      <Placa
        titulo={destino ? `Já descarregou em ${destino}?` : 'Já descarregou?'}
        fala={`Já descarregou${destino ? ` em ${destino}` : ''}? O MDF-e desta Nota está aberto. Se já descarregou, segure o botão Descarreguei por 1 segundo.`}
      >
        {naPlaca?.antes ? <View style={{ marginBottom: 14 }}>{naPlaca.antes}</View> : null}
        {!descarregando ? (
          <>
            {/* Com a coleta faltando, segurar abre a confirmação; com outro principal na tela, o Segurar é o de contorno. */}
            <Segurar texto="Descarreguei" ajuda="Segure por 1 segundo para encerrar"
              acao={() => (nota.proxima_coleta ? setAcao('FaltaColeta') : descarregar())} secundario={Boolean(nota.proxima_coleta || meioCancelada)} />
            <Text style={[p.apoio, { marginTop: 14 }]}>Isso encerra o MDF-e. O app não tem como desfazer.</Text>
            {naPlaca?.depois ? <View style={{ marginTop: 14 }}>{naPlaca.depois}</View> : null}
          </>
        ) : null}
        {acao === 'FaltaColeta' ? (
          <View>
            <Text style={e.texto}>{`Falta a coleta em ${nota.proxima_coleta}. Encerrar a viagem sem ela?`}</Text>
            <Botao e={e} texto="Encerrar a viagem sem ela" acao={descarregar} />
            {voltar}
          </View>
        ) : null}
        {acao === 'Descarreguei' ? (
          <View>
            <Text style={e.texto}>Esta Nota tem um MDF-e por estado de descarga. Em qual estado você descarregou?</Text>
            {mdfesAbertos.map((d) => (
              <Botao key={d.chave} e={e} texto={`Descarreguei em ${d.grupo?.split('/')[0] ?? ''}`} acao={() => pedir('Encerrar', 'encerrar', { chave: d.chave })} secundario />
            ))}
            {voltar}
          </View>
        ) : null}
      </Placa>
    ) : null;

  // O que dá para fazer, até quando e por que não vêm do servidor (rota/emissor/acoes.py): a tela não refaz a conta.
  const { Cancelar: cancelar, Encerrar: encerrar } = acoesDaNota;
  const cancela = Boolean(cancelar?.pode || cancelar?.antes);
  const daNfse = autorizado('NFS-e');
  const semViagem = Boolean(cancelar?.so_o_ciot || daNfse); // sem CT-e nem MDF-e, não há viagem para perguntar
  const acoes = (Object.entries(ACOES) as [keyof typeof ACOES, (typeof ACOES)['Cancelar']][]).filter(([nome]) => (nome === 'Cancelar' ? cancela : acoesDaNota[nome]?.pode));
  const subDoCancelar = cancelar?.so_o_ciot
    ? 'Cancela o CIOT que o app gerou.'
    : daNfse ? 'O prazo é o da prefeitura que emitiu a nota.' : `Só dá antes de o caminhão sair.${cancelar?.ate ? ` Limite: ${dataHora(cancelar.ate)}.` : ''}`;
  const corrige = Boolean(nota.correcao?.length);
  const algoErrado =
    acoes.length || daEntrega.length || cancelar || corrige || acao === 'Parou' ? (
      <Placa titulo="Algo errado?">
        {acao === 'Parou' ? (
          <View>
            {cancela ? <Text style={e.texto}>{VIAGEM_INICIADA}</Text> : <Text style={e.texto}>O MDF-e encerra na cidade onde o caminhão está agora.</Text>}
            {encerrar ? (
              <>
                {preencher(PAROU)}
                <Botao e={e} texto="Encerrar o MDF-e aqui" acao={() => pedir('Encerrar', 'encerrar', { local: { uf: dados.uf, municipio: dados.municipio } })} />
              </>
            ) : null}
            {voltar}
          </View>
        ) : null}
        {condutoresIncluidos(nota).map((c) => <View key={c.titulo} style={{ marginBottom: 12 }}><Aviso tom="ok" texto={`${c.titulo}, ${dataHora(c.quando)}`} /></View>)}
        {acoes.map(([nomeDaAcao, a], i) =>
          acao !== nomeDaAcao ? (
            // Sem CT-e nem MDF-e autorizado, ou na NFS-e, que não tem essa trava, Cancelar vai direto ao motivo.
            // Divisória e ar entre as linhas, como a Lista de pecas.tsx (a Placa daqui não tem gap).
            <View key={nomeDaAcao} style={[p.item, i === 0 && p.primeiro, i > 0 && p.fio]}>
              <LinhaLink icone={a.icone} titulo={nomeDaAcao} sub={nomeDaAcao === 'Cancelar' ? subDoCancelar : a.sub}
                acao={() => (setAcao(nomeDaAcao), setDados(semViagem ? { viagem_iniciada: '0' } : {}))} />
            </View>
          ) : nomeDaAcao === 'Cancelar' && !dados.viagem_iniciada ? (
            <View key={nomeDaAcao}>
              <Text style={e.texto}>A viagem já começou?</Text>
              <Botao e={e} texto="Não, o caminhão não saiu" acao={() => setDados({ viagem_iniciada: '0' })} />
              <Botao e={e} texto="Sim, a viagem começou" acao={() => (setAcao('Parou'), setDados({}))} secundario />
              {voltar}
            </View>
          ) : nomeDaAcao === 'Cancelar' && cancelar?.antes ? (
            <View key={nomeDaAcao}>
              <Text style={e.texto}>{`Passou o prazo para cancelar o MDF-e, de 24 horas. Como o caminhão não saiu, encerre o MDF-e em ${cancelar.antes.municipio}. Depois, volte aqui e cancele o CT-e${cancelar.ate ? `, até ${dataHora(cancelar.ate)}` : ''}.`}</Text>
              <Botao e={e} texto={`Encerrar o MDF-e em ${cancelar.antes.municipio}`} acao={() => pedir('Encerrar', 'encerrar', { local: cancelar.antes })} />
              {voltar}
            </View>
          ) : (
            <View key={nomeDaAcao}>
              {a.aviso ? <Text style={e.texto}>{a.aviso}</Text> : null}
              {nomeDaAcao === 'Cancelar' && daNfse ? (
                <>
                  <Text style={e.texto}>Depois de cancelada, a NFS-e não volta a valer.</Text>
                  <Escolha e={e} rotulo="Por que cancelar?" opcoes={MOTIVOS_DA_NFSE} valor={dados.codigo}
                    mudar={(codigo) => setDados({ ...dados, codigo, justificativa: codigo === '9' ? '' : MOTIVOS_DA_NFSE[codigo as '1' | '2'] })} />
                </>
              ) : nomeDaAcao === 'Cancelar' ? (
                <Escolha e={e} rotulo="Por que cancelar?" opcoes={OPCOES_DE_MOTIVO} valor={outroMotivo ? '' : dados.justificativa}
                  mudar={(justificativa) => setDados({ ...dados, justificativa })} />
              ) : null}
              {nomeDaAcao === 'Carta de correção' && daCarta.length > 1 ? (
                <Escolha e={e} rotulo="Qual CT-e saiu errado?" valor={dados.chave} mudar={(chave) => setDados({ ...dados, chave })}
                  opcoes={Object.fromEntries(nota.documentos.filter((d) => d.chave && daCarta.includes(d.chave)).map((d) => [d.chave!, deQuem(nota, d)]))} />
              ) : null}
              {nomeDaAcao === 'Carta de correção' ? (
                <Escolha e={e} rotulo="O que está errado?" opcoes={corrigiveis} valor={corrigivel}
                  mudar={(v) => setDados({ ...dados, grupo: v.split('/')[0], campo: v.split('/')[1] ?? '' })} />
              ) : null}
              {nomeDaAcao === 'Carta de correção' && corrigivel === '' ? preencher(OUTRO_CAMPO) : null}
              {nomeDaAcao !== 'Cancelar' || outroMotivo ? preencher(a.campos) : null}
              <Botao e={e} texto={a.enviar} acao={() => pedir(nomeDaAcao, a.metodo, dados)} ocupado={semMotivo || semCte} />
              {semMotivo ? <Text style={e.apoio}>Falta o motivo.</Text> : null}
              {semCte ? <Text style={e.apoio}>Falta escolher o CT-e.</Text> : null}
              {voltar}
            </View>
          ),
        )}
        {daEntrega.map(([nome, metodo, Formulario, titulo, sub, icone], i) => (
          <View key={nome} style={acao === nome ? undefined : [p.item, !acoes.length && i === 0 ? p.primeiro : p.fio]}>
            {acao === nome ? (
              <>
                <Formulario nota={nota} enviar={enviarDepois(nome, metodo)} />
                {voltar}
              </>
            ) : <LinhaLink icone={icone} titulo={titulo} sub={sub} acao={() => setAcao(nome)} />}
          </View>
        ))}
        {corrige ? (
          <View style={acao === 'Corrigir' ? undefined : [p.item, acoes.length + daEntrega.length ? p.fio : p.primeiro]}>
            {acao === 'Corrigir' ? (
              <>
                <Correcao nota={nota} agir={agir} cancela={cancela} carta={acoesDaNota['Carta de correção']?.pode ? () => (setAcao('Carta de correção'), setDados({})) : undefined} />
                {voltar}
              </>
            ) : <LinhaLink icone="pencil" titulo="O CT-e saiu com dado errado" sub="Valor do frete, quem paga, carga ou texto" acao={() => setAcao('Corrigir')} />}
          </View>
        ) : null}
        {/* Sem o Cancelar, quem parou no caminho ainda precisa encerrar fora do destino. */}
        {encerrar && !semMdfe && !cancela && acao !== 'Parou' ? (
          <View style={[p.item, acoes.length + daEntrega.length || corrige ? p.fio : p.primeiro]}>
            <LinhaLink icone="map-pin" titulo="Encerrar em outra cidade" sub="Se o caminhão parou antes da entrega" acao={() => (setAcao('Parou'), setDados({}))} />
          </View>
        ) : null}
        {cancelar && !cancela ? <Aviso tom="info" titulo="Não cancela mais" texto={cancelar.motivo ?? ''} /> : null}
      </Placa>
    ) : null;

  return { descarga, algoErrado };
}
