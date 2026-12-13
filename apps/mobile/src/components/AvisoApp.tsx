/**
 * Banner de aviso/manutenção publicado pelo painel ADM (tabela avisos_app;
 * a policy só entrega os vigentes). Texto renderizado como texto — nunca HTML.
 * Some ao fechar (até o próximo aviso) e relê a cada 5 min.
 * Com a API fora do ar, o aviso do projeto encerrado passa na frente: vem do próprio app porque, sem a AWS,
 * ninguém publica nada, e vale também no login porque o Supabase free pode estar pausado junto.
 */
import React, { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useTheme } from '../context/ThemeContext';
import { API_URL } from '../lib/api';
import { servidorForaDoAr } from '../lib/servidor';
import { supabase } from '../lib/supabase';
import Icon from './Icon';
import { BotaoIcone } from './ui';

interface Aviso {
  id: string;
  titulo?: string;
  mensagem: string;
  nivel: 'info' | 'alerta' | 'manutencao';
}

const RELER_MS = 5 * 60 * 1000;

// Precisa ser verdade tanto no desligamento definitivo quanto numa queda passageira.
const SERVIDOR_FORA: Aviso = {
  id: 'servidor-fora',
  titulo: 'Servidor fora do ar',
  mensagem:
    'O Routify é um TCC concluído em dezembro de 2026 e roda na AWS com crédito gratuito, que tem data para acabar. ' +
    'Sem o servidor, a busca de endereço, as rotas e o trânsito não funcionam.',
  nivel: 'manutencao',
};

export default function AvisoApp() {
  const { theme } = useTheme();
  const c = theme.colors;
  const insets = useSafeAreaInsets();
  const [publicado, setPublicado] = useState<Aviso | null>(null);
  const [servidorFora, setServidorFora] = useState(false);
  const [fechados, setFechados] = useState<string[]>([]);

  useEffect(() => {
    let vivo = true;
    const ler = async () => {
      const { data, error } = await supabase
        .from('avisos_app')
        .select('id, mensagem, nivel')
        .order('criado_em', { ascending: false })
        .limit(1);
      // Sem a migration de ações ADM a tabela não existe: segue sem banner.
      if (vivo && !error) setPublicado((data?.[0] as Aviso) ?? null);
    };
    const checar = async () => {
      const fora = await servidorForaDoAr(API_URL);
      if (vivo) setServidorFora(fora);
    };
    const tudo = () => {
      ler();
      checar();
    };
    tudo();
    const id = setInterval(tudo, RELER_MS);
    return () => {
      vivo = false;
      clearInterval(id);
    };
  }, []);

  const aviso = servidorFora ? SERVIDOR_FORA : publicado;
  if (!aviso || fechados.includes(aviso.id)) return null;

  const cor = { info: c.accent, alerta: c.warning, manutencao: c.danger }[aviso.nivel] ?? c.accent;
  const icone = { info: 'ion:information-circle', alerta: 'ion:warning-outline', manutencao: 'ion:construct-outline' }[aviso.nivel];

  return (
    <View
      pointerEvents="box-none"
      style={[styles.envelope, { top: insets.top + 8 }]}
      accessibilityRole="alert"
      accessibilityLiveRegion="polite"
    >
      <View
        style={[
          styles.banner,
          { backgroundColor: c.surface, borderColor: c.border, borderLeftColor: cor, boxShadow: `0 10px 30px ${c.shadowMedium}` },
        ]}
      >
        <Icon name={icone} size={18} color={cor} />
        <View style={styles.texto}>
          {aviso.titulo && <Text style={[theme.typography.h4, { color: c.text }]}>{aviso.titulo}</Text>}
          <Text style={[theme.typography.caption, { color: aviso.titulo ? c.textMuted : c.text }]}>{aviso.mensagem}</Text>
        </View>
        <BotaoIcone icone="ion:close" rotulo="Fechar aviso" onPress={() => setFechados((f) => [...f, aviso.id])} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  envelope: { position: 'absolute', left: 0, right: 0, alignItems: 'center', zIndex: 50, paddingHorizontal: 16 },
  texto: { flex: 1, gap: 2 },
  banner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    maxWidth: 640,
    width: '100%',
    paddingHorizontal: 14,
    paddingVertical: 10,
    borderRadius: 12,
    borderWidth: 1,
    borderLeftWidth: 4,
  },
});
