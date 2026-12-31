import { useRouter } from 'expo-router';
import { useState } from 'react';
import { Linking, Text, View } from 'react-native';

import { chamar } from '../api';
import { Botao, Campo, Escolha, Resumo } from '../componentes';
import { Aviso, botoes, dataHora, e as p, Placa, real, Texto } from '../pecas';
import { emNumero, noCampo } from '../dinheiro';
import { nomesDe, useEstilos, type Agir, type Nota } from './comum';
import { OQueFalta, Tributos } from './conferir';
import * as br from '../formatos';

// O CT-e saiu com dado errado: a pessoa diz o que está errado e a tela leva ao que a lei deixa fazer. Prazos e recusas vêm do
// servidor (rota/emissor/correcao.py), com a fonte de cada regra.
const ERRADO = {
  valor_a_mais: 'O frete, cobrei a mais',
  valor_a_menos: 'O frete, cobrei a menos',
  quem_paga: 'Quem paga o frete',
  carga: 'O peso ou o valor da carga',
  partes: 'Remetente, destinatário, cidade ou data',
  texto: 'Outra informação escrita',
};
const TOMA: Record<string, string> = { '0': 'Remetente', '3': 'Destinatário' };

/** `carta`: abre a carta de correção, se ela ainda cabe. `cancela`: a Nota ainda cancela, se o caminhão não saiu. */
export function Correcao({ nota, agir, carta, cancela }: { nota: Nota; agir: Agir; carta?: () => void; cancela: boolean }) {
  const { e } = useEstilos();
  const router = useRouter();
  const ctes = nota.correcao ?? [];
  const [escolhida, setEscolhida] = useState<string>();
  const [errado, setErrado] = useState<string>();
  const [dados, setDados] = useState<Record<string, string>>({});
  const cte = ctes.length === 1 ? ctes[0] : ctes.find((c) => c.chave === escolhida);
  const abrir = (nome: string) => router.push({ pathname: '/nota', params: { nome } });
  const campo = (nome: string, rotulo: string, atual?: number) => (
    <Campo e={e} rotulo={rotulo} formato={nome === 'peso' ? 'numero' : 'dinheiro'} valor={dados[nome] ?? (atual ? noCampo(atual) : '')} mudar={(v) => setDados({ ...dados, [nome]: v })} />
  );
  // O CT-e Simplificado não aceita complementar: a diferença a menos sai no substituto, sem o desacordo de quem paga
  // (Ajuste SINIEF 09/07, cl. 3ª-B, §§ 3º e 4º).
  const aMenos = errado === 'valor_a_menos';
  const complementar = aMenos && !nota.simplificado;
  const porque = cte && (complementar ? cte.sem_complementar : cte.sem_substituto);
  const preparar = () =>
    agir(async () => {
      const corpo = errado === 'quem_paga' ? { toma: dados.toma } : errado === 'carga'
        ? { peso: emNumero(dados.peso ?? cte!.peso), valor_carga: emNumero(dados.valor_carga ?? cte!.valor_carga) }
        : { valor: emNumero(dados.valor) };
      abrir(await chamar('rota.emissor.correcao.preparar', { nota: nota.name, chave: cte!.chave, motivo: errado, ...corpo }));
    });
  const pagadores = Object.entries(cte?.pagadores ?? {});

  return (
    <View style={{ gap: 12 }}>
      {ctes.length > 1 ? (
        <Escolha e={e} rotulo="Qual CT-e saiu errado?" valor={escolhida} mudar={setEscolhida}
          opcoes={Object.fromEntries(ctes.map((c) => [c.chave, `Número ${c.numero}, ${real(c.valor)}`]))} />
      ) : null}
      {cte?.feitas.map((f) => <Botao key={f.nota} e={e} secundario texto={f.tipo === 'Substituto' ? 'Ver o CT-e novo' : 'Ver o CT-e complementar'} acao={() => abrir(f.nota)} />)}
      {cte?.em_curso ? (
        <>
          <Texto>Você já começou a corrigir este CT-e. Abra para emitir, ou escolha de novo aqui embaixo para trocar os dados.</Texto>
          <Botao e={e} secundario texto="Abrir a correção" acao={() => abrir(cte.em_curso!)} />
        </>
      ) : null}
      {cte ? <Escolha e={e} rotulo="O que saiu errado?" opcoes={ERRADO} valor={errado} mudar={(v) => (setErrado(v), setDados({}))} /> : null}
      {!cte || !errado ? null : errado === 'texto' ? (
        carta ? (
          <>
            <Texto>A carta de correção resolve. Ela não muda valor, imposto, quem participa nem data.</Texto>
            <Botao e={e} texto="Fazer a carta de correção" acao={carta} />
          </>
        ) : <Aviso texto="A carta de correção não cabe mais neste CT-e." />
      ) : (
        <>
          {cancela ? <Aviso tom="info" texto="O caminhão ainda não saiu? Então é mais simples cancelar e fazer outra Nota: volte e toque em Cancelar." /> : null}
          {errado === 'partes' ? (
            cancela ? null : <Aviso texto="Isso não se corrige depois da viagem: a SEFAZ só aceita cancelar, e o prazo passou. Fale com o seu contador." />
          ) : porque ? <Aviso texto={porque} /> : errado === 'quem_paga' && !pagadores.length ? (
            <Aviso texto="O app só passa o frete para o remetente ou o destinatário deste CT-e, no mesmo estado de quem pagava, e aqui não há outro. Fale com o seu contador." />
          ) : (
            <>
              {complementar ? (
                <Texto>Sai um CT-e complementar, só com a diferença. O primeiro continua valendo.</Texto>
              ) : (
                <>
                  <Texto>{`Sai um CT-e substituto, que fica no lugar do errado. Ele vai até ${dataHora(cte.substituto_ate)}, uma vez só, e não dá para cancelar.`}</Texto>
                  {aMenos ? null : (
                    <>
                      <Texto>{`Antes, quem paga o frete precisa registrar na SEFAZ que o serviço está em desacordo, até ${dataHora(cte.desacordo_ate)}. Sem isso, a SEFAZ recusa. Mande o pedido:`}</Texto>
                      <Botao e={e} secundario icone="share-2" texto="Pedir pelo WhatsApp" acao={() => Linking.openURL(`https://wa.me/?text=${encodeURIComponent(cte.mensagem)}`)} />
                    </>
                  )}
                </>
              )}
              {errado === 'quem_paga' ? (
                <Escolha e={e} rotulo="Quem paga o frete?" valor={dados.toma} mudar={(toma) => setDados({ toma })}
                  opcoes={Object.fromEntries(pagadores.map(([codigo, nome]) => [codigo, `${TOMA[codigo]}: ${nome}`]))} />
              ) : errado === 'carga' ? (
                <>
                  {campo('peso', 'Peso certo (kg)', cte.peso)}
                  {campo('valor_carga', 'Valor certo da carga (R$)', cte.valor_carga)}
                </>
              ) : campo('valor', `Valor certo do frete inteiro (R$). No CT-e está ${real(cte.valor)}`)}
              <Botao e={e} texto={complementar ? 'Preparar o complementar' : aMenos ? 'Preparar o substituto' : 'Quem paga já registrou: preparar'} acao={preparar}
                ocupado={errado === 'quem_paga' ? !dados.toma : errado !== 'carga' && !emNumero(dados.valor)} />
            </>
          )}
        </>
      )}
    </View>
  );
}

/** A correção pronta: os dados são os do CT-e corrigido, e só falta o toque em Emitir. Para trocar algo, recomeça na Nota dele. */
export function ConferirCorrecao({ nota, emitir }: { nota: Nota; emitir: () => void }) {
  const substituto = Boolean(nota.cte_substituido);
  return (
    <Placa titulo={substituto ? 'Conferir o CT-e substituto' : 'Conferir o CT-e complementar'}>
      <Resumo e={p} rotulo="Por que" valor={nota.correcao_motivo} />
      <Resumo e={p} rotulo={substituto ? 'Valor do frete' : 'Diferença do frete'} valor={real(Number(nota.valor_frete))} />
      <Resumo e={p} rotulo="Quem paga" valor={nomesDe(nota, TOMA[String(nota.toma)] ?? 'Tomador')[0]} />
      {substituto ? <Resumo e={p} rotulo="Peso e valor da carga" valor={`${br.peso(Number(nota.peso))}, ${real(Number(nota.valor_carga))}`} /> : null}
      <Resumo e={p} rotulo={substituto ? 'Fica no lugar do CT-e' : 'Completa o CT-e'} valor={br.chave(nota.cte_substituido ?? nota.cte_complementado)} />
      <Texto>{substituto ? 'Depois de autorizado, o substituto não cancela. O MDF-e da viagem não muda.' : 'O CT-e e o MDF-e da viagem não mudam.'}</Texto>
      <Tributos nota={nota} />
      {nota.pendencias.length ? <OQueFalta pendencias={nota.pendencias} /> : <Botao e={botoes} icone="send" texto="Emitir" acao={emitir} />}
    </Placa>
  );
}
