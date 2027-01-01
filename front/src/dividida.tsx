import { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, Escolha, Resumo, useAcao } from './componentes';
import { asPlacas, quando, quilometros, quilos, real, type Dividida, type Dividir } from './frete';
import { dinheiro } from './dinheiro';
import { Aviso, botoes, daEscolha, e, LinkTexto, Placa } from './pecas';
import { useNaVolta } from './reler';


type Conta = { soma: number; piso: number | null; km: number | null; aviso: string | null };
type Caminhao = Conta & {
  frete: string; aberta: boolean; situacao: string; pedagio: number;
  cargas: { frete: string; rota: string; valor: number; peso_kg: number; pedagio: number }[];
  paradas: { tipo: string; municipio: string; uf: string; janela_inicio: string; janela_fim: string }[];
};

/** A soma do caminhão contra o piso da viagem inteira. O app avisa, e quem decide é quem leva. */
const DaConta = ({ soma, piso, km, aviso }: Conta) => (
  <>
    <Resumo e={e} rotulo="O caminhão paga" valor={real(soma)} />
    {piso != null && <Resumo e={e} rotulo="Piso da ANTT da viagem inteira" valor={`${real(piso)}${km == null ? '' : `, ${quilometros(km)}`}`} />}
    <Aviso tom="aviso" texto={aviso ?? ''} />
  </>
);

/** Antes de fechar: levar esta Carga sozinha ou junto com a de outro Frete dele (#117). */
export function JuntarCarga({ dividir, mudar }: { dividir: Dividir; mudar: (junto: string) => void }) {
  return (
    <>
      <Text style={e.apoio}>Esta Carga aceita dividir o caminhão com a de outra Empresa. São no máximo duas, com o CIOT gerado depois que você fechar o caminhão.</Text>
      {!!dividir.fretes.length && (
        <Escolha
          e={daEscolha}
          rotulo="Levar junto com outro Frete seu"
          opcoes={{ '': 'Não, em outra viagem', ...Object.fromEntries(dividir.fretes.map((f) => [f.frete, `${f.rota}, ${real(f.valor)}, no ${asPlacas(f.placas)}`])) }}
          valor={dividir.junto ?? ''} mudar={mudar}
        />
      )}
      <DaConta {...dividir} />
    </>
  );
}

/** Quem leva vê as cargas do caminhão, a soma e o piso, e fecha o caminhão. Só depois disso a primeira Empresa gera o CIOT. */
export function CaminhaoDividido({ frete, depois }: { frete: string; depois: () => Promise<unknown> }) {
  const { erro, ocupado, agir, calado } = useAcao();
  const [tela, setTela] = useState<Caminhao>();
  const [pedagio, setPedagio] = useState('');
  const ler = useCallback(async () => setTela(await chamar(`rota.frete.dividida.ver?frete=${encodeURIComponent(frete)}`)), [frete]);
  useEffect(() => {
    agir(ler);
  }, [agir, ler]);
  useNaVolta(() => calado(ler)); // a outra carga entra ou sai sem esta tela saber; o pedágio digitado fica
  if (!tela) return <Aviso texto={erro} />;
  const duas = tela.cargas.length > 1;
  const fechar = () =>
    agir(async () => {
      const valor = duas ? Number(dinheiro(pedagio)) : 0;
      if (!Number.isFinite(valor) || valor < 0) throw new Error('Confira o pedágio: escreva só o valor, como 150,50. Sem pedágio na rota, digite 0.');
      try {
        setTela(await chamar('rota.frete.dividida.fechar', { frete, soma: tela.soma, pedagio: valor }));
      } catch (e) {
        await ler().catch(() => {}); // a outra carga entrou ou saiu agora: mostra a soma nova
        throw e;
      }
      await depois();
    });
  return (
    <Placa titulo="Cargas deste caminhão">
      {tela.cargas.map((c) => (
        <Resumo key={c.frete} e={e} rotulo={c.rota} valor={`${real(c.valor)}, ${quilos(c.peso_kg)}${c.pedagio ? `, mais ${real(c.pedagio)} de pedágio` : ''}`} />
      ))}
      {duas && tela.paradas.map((p, i) => (
        <Text key={i} style={e.apoio}>{`${i + 1}. ${p.tipo} em ${p.municipio}/${p.uf}, de ${quando(p.janela_inicio)} até ${quando(p.janela_fim)}`}</Text>
      ))}
      <DaConta {...tela} />
      {tela.aberta && tela.situacao === 'Contratado' && (
        <>
          <Text style={e.apoio}>
            {duas
              ? 'Feche o caminhão antes de sair. A Empresa que contratou primeiro gera o CIOT de carga fracionada, e sem ele você não sai.'
              : 'Ainda dá para juntar a carga de outra Empresa. Se fechar agora, o caminhão vai só com esta, e a Empresa completa o valor até o piso da ANTT.'}
          </Text>
          {duas && (
            <>
              <Campo e={botoes} rotulo="Pedágio da viagem inteira (R$)" formato="dinheiro" valor={pedagio} mudar={setPedagio} />
              <Text style={e.apoio}>Com duas cargas não há Vale-Pedágio. O app divide o pedágio entre as Empresas, e cada uma paga a parte dela junto com o frete. Sem pedágio na rota, digite 0.</Text>
            </>
          )}
          {(!duas || !!pedagio.trim()) && <Botao e={botoes} texto="Fechar o caminhão" ocupado={ocupado} acao={fechar} />}
        </>
      )}
      <Aviso texto={erro} />
    </Placa>
  );
}

/** O que cada lado precisa saber da divisão. À Empresa, só que há mais uma carga e o horário em que o caminhão está ocupado. */
export function DaDividida({ d, empresa, pedagio }: { d: Dividida; empresa: boolean; pedagio?: number }) {
  const outra = d.ocupado ? ` O caminhão está ocupado com ela de ${quando(d.ocupado.inicio)} até ${quando(d.ocupado.fim)}.` : '';
  return (
    <View style={{ gap: 12 }}>
      {d.mais_uma && <Text role="status" style={e.apoio}>{`Este caminhão leva mais uma carga.${outra}`}</Text>}
      {empresa && (
        <Text role="status" style={e.apoio}>
          {d.aberta
            ? 'Quem leva ainda não fechou o caminhão. O CIOT só sai depois disso, porque muda se houver mais uma carga. Avisamos você.'
            : !d.com_duas
              ? 'O caminhão vai só com a sua carga: o CIOT é o de carga lotação, e o pedágio vai por Vale-Pedágio.'
              : d.gera_o_ciot
                ? 'O CIOT da viagem é com você, que contratou primeiro. Gere no seu parceiro o de carga fracionada, com mais de um contratante.'
                : 'O CIOT da viagem é de quem contratou primeiro. Você não precisa gerar outro.'}
        </Text>
      )}
      {!!pedagio && <Resumo e={e} rotulo="Pedágio desta carga" valor={`${real(pedagio)}, somado ao frete e destacado no CT-e`} />}
      {!!d.outro && <LinkTexto href={{ pathname: '/frete/viagem', params: { f: d.outro.frete } }} texto={`Abrir a outra carga: ${d.outro.rota}`} />}
    </View>
  );
}
