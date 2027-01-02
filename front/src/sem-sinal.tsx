// O aviso do que está guardado sem sinal, em toda tela: do rascunho da Nota (#68), diz que o documento ainda não
// existe; do registro da Viagem (#100), que ele vai sozinho e com a hora certa. Com o sinal de volta (ou a cada tela
// nova, depois do login) sobe sozinho, e a Nota pede para conferir.
import { Link, usePathname } from 'expo-router';
import { useEffect, useState } from 'react';
import { Botao } from './componentes';
import { Aviso, botoes, e } from './pecas';
import { cor } from './tema';
import { StyleSheet, Text, View } from 'react-native';

import { enviarPontos } from './localizacao';
import { doRegistro, pendentes as guardados, subir, type Subida } from './rascunho';
import { aoVoltarOSinal, useSemSinal, useVez } from './sinal';
import { conferirDacte } from './viagem';

export const SEM_SINAL = 'Sem sinal: o rascunho está guardado neste aparelho e sobe quando o sinal voltar. O documento ainda não existe e a carga não pode sair sem ele.';
const ABERTO = 'Este rascunho ainda não é documento e a carga não pode sair com ele. Toque em Conferir para ele subir.';
export const REGISTRO_GUARDADO = 'Sem sinal: o que você registrou na Viagem está guardado neste aparelho. Vai sozinho quando o sinal voltar, com a hora em que você registrou.';
const PAGAMENTO_GUARDADO = 'Sem sinal: a sua marca de pagamento está guardada neste aparelho. Ela vai sozinha quando o sinal voltar.';

export function RascunhosSemSinal() {
  const tela = usePathname();
  const vez = useVez();
  const semSinal = useSemSinal();
  const [aberto, setAberto] = useState(false);
  const [pendentes, setPendentes] = useState({ notas: 0, registros: 0, pagamentos: 0 });
  const [prontas, setProntas] = useState<string[]>([]);
  const [erro, setErro] = useState<string>();

  useEffect(() => {
    let relogio: ReturnType<typeof setTimeout> | undefined;
    let espera = 5_000;
    let saiu = false;
    const sincronizar = async () => {
      const { subidas, erro: recusa, aberto: naTela, semRede } = await subir().catch((): Subida => ({ subidas: [] }));
      void enviarPontos(); // os pontos do trajeto (#103), depois do Liberado que abre a janela deles
      const faltam = await guardados().catch(() => []);
      const doFrete = faltam.flatMap((r) => doRegistro(r) ?? []);
      const aberturas = doFrete.filter((r) => r.metodo === 'rota.frete.fiscalizacao.abriu').length; // vão sozinhas, sem recado
      const pagamentos = doFrete.filter((r) => r.metodo === 'rota.frete.pagamento.marcar').length;
      const registros = doFrete.length - pagamentos - aberturas;
      const naViagem = tela === '/frete/viagem'; // lá quem avisa é a própria tela, que muda sem trocar de endereço
      if (!naViagem) void conferirDacte().catch(() => {});
      // Duas buscas podem esperar a mesma subida: cada Nota aparece uma vez.
      setProntas((atuais) => [...new Set([...atuais, ...subidas.map((n) => n.name)])]);
      setPendentes({ notas: faltam.length - doFrete.length, registros: naViagem ? 0 : registros, pagamentos: tela === '/frete/pagamentos' ? 0 : pagamentos });
      setErro(recusa);
      setAberto(Boolean(naTela));
      // Na estrada o primeiro pedido depois que o sinal volta costuma falhar, e o navegador não avisa de novo.
      if (!semRede || saiu) return;
      clearTimeout(relogio);
      relogio = setTimeout(sincronizar, espera);
      espera = Math.min(espera * 2, 60_000);
    };
    sincronizar();
    const parar = aoVoltarOSinal(sincronizar);
    return () => {
      saiu = true;
      clearTimeout(relogio);
      parar();
    };
  }, [tela, vez]);

  return (
    <View>
      {pendentes.notas || pendentes.registros || pendentes.pagamentos ? (
        <Text accessibilityRole="alert" style={styles.aviso}>
          {erro ?? [pendentes.registros && REGISTRO_GUARDADO, pendentes.pagamentos && PAGAMENTO_GUARDADO, pendentes.notas && (aberto && !semSinal ? ABERTO : SEM_SINAL)].filter(Boolean).join(' ')}
        </Text>
      ) : null}
      {prontas.map((nome) => (
        <Link key={nome} href={{ pathname: '/nota', params: { nome } }} style={styles.pronta}>
          Sua nota está pronta, confira e toque em Emitir.
        </Link>
      ))}
    </View>
  );
}

/** O que o servidor recusou. Só sai do aparelho depois de um sim. Use com `key={id}`: a pergunta é de um guardado só. */
export function Recusado({ texto, botao, ocupado, apagar }: { texto: string; botao: string; ocupado: boolean; apagar: () => void }) {
  const [perguntando, setPerguntando] = useState(false);
  return (
    <>
      <Aviso texto={texto} />
      {!perguntando ? <Botao e={botoes} secundario texto={botao} ocupado={ocupado} acao={() => setPerguntando(true)} /> : (
        <>
          <Text role="alert" style={e.texto}>O que está guardado aqui some do aparelho, com a hora e a foto, e não chega a ninguém. Não dá para desfazer. Quer mesmo apagar?</Text>
          <Botao e={botoes} secundario texto="Sim, apagar" ocupado={ocupado} acao={apagar} />
          <Botao e={botoes} secundario texto="Voltar" ocupado={ocupado} acao={() => setPerguntando(false)} />
        </>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  aviso: { backgroundColor: cor.aviso, color: cor.sobreAcao, fontWeight: '700', padding: 8, textAlign: 'center' },
  pronta: { backgroundColor: cor.acao, color: cor.sobreAcao, fontWeight: '700', padding: 8, textAlign: 'center' },
});
