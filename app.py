def maliyet_egirisi_ciz(D, a_toplam, h, g_ek, ek_baz, pi_hat, pi_sabit, model3_aktif, Q_opt, b_opt, pb):
    """Q aralığında yıllık toplam maliyeti çizer ve optimum Q* noktasını işaretler."""
    q_min = max(10, int(0.3 * Q_opt))
    q_max = max(q_min + 50, int(1.8 * Q_opt))
    qs = [q_min + i * (q_max - q_min) / 120 for i in range(121)]
    toplamlar = []

    for q in qs:
        if not model3_aktif:
            i_max = q
            i_ort = q / 2.0
            ek_d = g_ek * (i_ort if ek_baz == BAZ_ORT else i_max)
            k_val = (D / q) * a_toplam + i_ort * h + ek_d
        else:
            denom = h + g_ek + pi_hat if ek_baz == BAZ_ORT else h + pi_hat
            b_q = max(0.0, min(q - 1e-6, ((h + g_ek) * q - pi_sabit * D) / denom))
            i_max = q - b_q
            i_ort = (i_max ** 2) / (2.0 * q)
            b_ort = (b_q ** 2) / (2.0 * q)
            ek_d = g_ek * (i_ort if ek_baz == BAZ_ORT else i_max)
            k_val = (
                (D / q) * a_toplam
                + i_ort * h
                + ek_d
                + b_ort * pi_hat
                + (D / q) * pi_sabit * b_q
            )
        toplamlar.append(k_val)

    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.plot(qs, toplamlar, color=MAVI, linewidth=2.2, label="Toplam Yıllık Maliyet (Ek/Sabit C hariç)")
    ax.axvline(Q_opt, color=KIRMIZI, linestyle="--", linewidth=1.4, label=f"Optimum Q* = {Q_opt}")
    ax.set_title("Sipariş Miktarına (Q) Göre Maliyet Eğrisi", color=LACIVERT, fontweight="bold", loc="left")
    ax.set_xlabel("Sipariş Miktarı Q (Adet)", color=GRI)
    ax.set_ylabel(f"Yıllık Maliyet ({pb}/Yıl)", color=GRI)
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="upper right", frameon=False)
    fig.tight_layout()
    return fig
