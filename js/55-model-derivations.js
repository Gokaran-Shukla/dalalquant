'use strict';
/* ============================== MODEL DERIVATIONS ==============================
   One section per model: idea → assumptions → derivation → what the code does → where it breaks → questions with answers.
   Text uses $…$ for inline and $$…$$ for display maths (KaTeX). Colour = kind of quantity, the same everywhere. */
const MD = { at: null };
const MD_DARK = { px: '#F5A524', rr: '#34D399', sg: '#22D3EE', wt: '#A78BFA', sl: '#60A5FA', ct: '#F87171' }, MD_LIGHT = { px: '#B45309', rr: '#047857', sg: '#0E7490', wt: '#6D28D9', sl: '#1D4ED8', ct: '#B91C1C' };
const mdCol = () => document.documentElement.dataset.theme === 'light' ? MD_LIGHT : MD_DARK;
const mdMacros = () => Object.fromEntries(Object.entries(mdCol()).map(([k, c]) => ['\\' + k, `\\textcolor{#${c}}{#1}`]));
const mdT = s => s.split('$$').map((p, i) => i % 2 ? `<div class="eq" data-tex="${esc(p.trim())}"></div>` : p.split('$').map((q, j) => j % 2 ? `<span data-tex="${esc(q)}"></span>` : q).join('')).join('');
const R_ = String.raw;
const MD_DOC = [
['g', 'Foundations'],
['found', 'Returns, risk and the one equation behind every back-test', {
 idea: R_`Before any model: what is being predicted, and how is a portfolio's daily result computed? Get this wrong and every later number is wrong.`,
 steps: [R_`The simple return of stock $i$ is $\rr{r_{i,t}}=\px{P_{i,t}}/\px{P_{i,t-1}}-1$. Simple returns add up across stocks, log returns add up over time. Portfolios need the first.`,
 R_`Put a fraction $\wt{w_i}$ of capital in each stock and the rest, $1-\sum_i\wt{w_i}$, in cash at the daily rate $\ct{r_f}$:$$\rr{r_p}=\sum_i\wt{w_i}\rr{r_i}+\Big(1-\sum_i\wt{w_i}\Big)\ct{r_f}=\ct{r_f}+\sum_i\wt{w_i}(\rr{r_i}-\ct{r_f})$$`,
 R_`With futures, no arbitrage fixes the price: $\px{F}=\px{P}e^{\ct{r_f}T}$. Buying the stock with borrowed money and buying the future must cost the same. So a future earns about $\rr{r_i}-\ct{r_f}$, and your capital earns $\ct{r_f}$ as collateral. That gives the same formula, now with $\wt{w_i}<0$ allowed.`,
 R_`Prices move, so weights drift without any trade: $\wt{w_i}\leftarrow\wt{w_i}(1+\rr{r_i})/(1+\rr{r_p})$. Going back to the target $\wt{w_i^*}$ costs $\ct{c}\sum_i|\wt{w_i^*}-\wt{w_i}|$.`,
 R_`Growth loses to volatility. Expand the log: $E[\ln(1+\rr r)]\approx\rr\mu-\tfrac12\sg{\sigma^2}$. Losing 50% needs a gain of 100% to recover. This is why risk control raises long-run wealth even with zero forecasting skill.`],
 algo: R_`Signal at the close of day $t$, trade at the close of day $t+1$, first return earned on day $t+2$.`,
 fails: R_`Futures basis, dividends and margin calls are simplified. Real fills can be worse than the close, above all on days when everyone sells.`,
 qa: [['Why must the signal use only data up to the day before the trade?', R_`Otherwise the test buys with knowledge of the price it is about to pay. In short-term reversal this alone can turn a losing model into a “great” one. Switch the trade delay to “Same close” in the Arena and compare.`]], ref: 'Hull, Options, Futures and Other Derivatives' }],
['capm', 'CAPM, APT and factor models: what decides a price', {
 idea: R_`A price is expected future cash discounted for risk. Factor models say which risk earns a reward. Risk systems such as Barra, used across the industry, are built this way.`,
 steps: [R_`No arbitrage implies a positive discount factor $M$ with $\px{P_t}=E_t[M_{t+1}(\px{P_{t+1}}+D_{t+1})]$, or $1=E[M(1+\rr r)]$. For the riskless asset, $E[M]=1/(1+\ct{r_f})$.`,
 R_`Use $E[M\rr r]=E[M]E[\rr r]+\operatorname{Cov}(M,\rr r)$:$$E[\rr{r_i}]-\ct{r_f}=-(1+\ct{r_f})\operatorname{Cov}(M,\rr{r_i})$$A stock earns more if it pays badly when money is precious ($M$ high).`,
 R_`Let $M=a-b\,\rr{r_m}$ (investors are poor when the market falls). Then $E[\rr{r_i}]-\ct{r_f}=k\operatorname{Cov}(\rr{r_m},\rr{r_i})$. Apply it to the market itself to find $k=(E[\rr{r_m}]-\ct{r_f})/\sg{\sigma_m^2}$. This is the CAPM:$$E[\rr{r_i}]-\ct{r_f}=\beta_i\,(E[\rr{r_m}]-\ct{r_f}),\qquad \beta_i=\frac{\operatorname{Cov}(\rr{r_i},\rr{r_m})}{\sg{\sigma_m^2}}$$`,
 R_`With several factors $f_k$ in $M$, or by Ross's argument that a diversified portfolio with no factor exposure must earn $\ct{r_f}$: $E[\rr{r_i}]-\ct{r_f}=\sum_k\beta_{ik}\lambda_k$. Fama–French use market, size, value, profitability and investment.`,
 R_`The factor model also makes risk computable: $\sg\Sigma=B\,\sg{\Sigma_f}B'+\sg D$. For 200 stocks and 5 factors that is about 1,215 numbers instead of 20,100.`],
 algo: R_`The Arena uses step 3 to judge every model. It regresses the model's excess return on the benchmark's; the intercept, called <b>skill</b> (alpha), is what the market does not explain.`,
 fails: R_`Beta alone explains average returns poorly in the data. Which factors are real is disputed: hundreds were published and many vanished out of sample. Every alpha test is also a test of the chosen factor model (the joint-hypothesis problem).`,
 qa: [['A fund earned 25% when the market earned 20%, with beta 1.5 and cash at 6%. Did it show skill?', R_`No. CAPM predicts $6+1.5\times(20-6)=27\%$. Its alpha is $-2\%$.`]], ref: 'Sharpe (1964); Ross (1976); Fama and French (1993, 2015); Cochrane, Asset Pricing' }],

['g', 'Trend'],
['tsmom', 'Time-series momentum', {
 idea: R_`If an asset rose over the past year, hold it; if it fell, avoid or short it. Managed-futures funds are the classic users, and the reference study was written by researchers linked to AQR.`,
 steps: [R_`Suppose the expected return moves slowly: $\rr{r_t}=\mu_{t-1}+\varepsilon_t$, with $\mu_t=\phi\mu_{t-1}+u_t$ and $\phi$ near 1. We never see $\mu$, only returns.`,
 R_`The past $L$-day return $\sl{R}=\sum\rr{r}$ holds signal and noise. The best linear forecast is$$E[\mu_t\mid \sl R]=\frac{\operatorname{Cov}(\mu_t,\sl R)}{\operatorname{Var}(\sl R)}\,\sl R$$The slope is positive when $\phi>0$. So the sign of the past return is the sign of the forecast.`,
 R_`Give each asset equal risk, not equal money: $\wt{w_i}=\operatorname{sign}(\sl{R_i})\,\dfrac{\sg{\sigma^*}}{\sg{\hat\sigma_i}}\,\dfrac1N$. Its risk is then $\sg{\sigma^*}/N$ whatever the stock.`,
 R_`Expected profit of a position held in proportion to its past return: $E[\rr{r_{t-1}}\rr{r_t}]=\operatorname{Cov}(\rr{r_{t-1}},\rr{r_t})+\rr\mu^2$. Part comes from autocorrelation and part just from being long something with a positive average. A critic must separate the two, which is why skill is measured after removing beta.`],
 algo: R_`Monthly. $L=252$ days, $\sg{\sigma^*}=25\%$, volatility over 60 days. Total position capped at 100% (shares) or 200% (futures).`,
 fails: R_`Sharp reversals (March to April 2020), sideways markets, and one market: funds rely on trends in dozens of commodities, bonds and currencies. Stocks of one country mostly trend together, so diversification is small here.`,
 qa: [['Why does this model often lag in a strong bull market but fall less in a crash?', R_`It holds cash in stocks that fell, so its beta is below 1. That is lower exposure, not necessarily skill. Compare its skill figure, not its return.`]], ref: 'Moskowitz, Ooi and Pedersen (2012), Journal of Financial Economics' }],
['ewmac', 'Moving-average trend (EWMAC)', {
 idea: R_`A fast average above a slow one means the price has been rising. The position grows with the strength of the gap instead of flipping between on and off.`,
 steps: [R_`An exponential average with span $h$: $\px{E_t}=\px{E_{t-1}}+k(\px{P_t}-\px{E_{t-1}})$, $k=\tfrac{2}{h+1}$. Unrolled: $\px{E_t}=\sum_{j\ge0}k(1-k)^j\px{P_{t-j}}$.`,
 R_`Write old prices with price changes, $\px{P_{t-j}}=\px{P_t}-\sum_{i<j}\Delta_{t-i}$. Then $\px{P_t}-\px{E_t}=\sum_{i\ge0}(1-k)^{i+1}\Delta_{t-i}$.`,
 R_`Subtract two of these:$$\sl{S_t}=\px{E^{f}_t}-\px{E^{s}_t}=\sum_{i\ge0}\big[(1-k_s)^{i+1}-(1-k_f)^{i+1}\big]\Delta_{t-i}$$Every weight is positive. So a crossover is just a weighted sum of past price changes: momentum with a smooth hump-shaped window, not a separate phenomenon.`,
 R_`Divide by price times volatility to compare stocks: $\sl z=\sl S/(\px P\,\sg\sigma\sqrt{h_f})$, then clip to $[-1,1]$.`],
 algo: R_`Weekly. Spans 16 and 64 days. Same risk sizing as time-series momentum.`,
 fails: R_`Whipsaws: in a sideways market it buys high and sells low repeatedly. Each loss is small, but they add up with costs.`,
 qa: [['Someone found that 13/47 days beats 16/64. Should you switch?', R_`No. Step 3 shows both are nearly the same weighted sum. A real effect cannot depend on such a tiny change, so the difference is noise. Use “Test other settings” to see this.`]], ref: 'Levine and Pedersen (2016), Which Trend Is Your Friend?; Carver, Systematic Trading' }],
['donch', 'Channel breakout (Donchian)', {
 idea: R_`Buy when the price passes its highest close in $n$ days. Leave when it falls below the lowest close in $n/2$ days. Made famous by the Turtle traders.`,
 steps: [R_`State $\wt{s_t}\in\{-1,0,1\}$. Enter long if $\px{P_t}>\max(\px{P_{t-n}},\dots,\px{P_{t-1}})$, short if below the minimum. Exit a long when $\px{P_t}<\min(\px{P_{t-n/2}},\dots,\px{P_{t-1}})$.`,
 R_`What does chance produce? For a driftless random walk with symmetric, continuous, independent steps, today's point is above all $n$ earlier ones with probability $\binom{2n}{n}2^{-2n}$, whatever the step distribution. This is Sparre Andersen's theorem.`,
 R_`By Stirling's formula this is about $1/\sqrt{\pi n}$: around 5.6% of days for $n=100$. Breakouts happen all the time without any trend.`,
 R_`A driftless price is a martingale, so by the optional stopping theorem any entry and exit rule has expected gain $E[\px{P_\tau}-\px{P_0}]=0$, minus cost. Only real drift after the breakout can pay.`,
 R_`What the rule does change is the shape: many small losses and few large wins (positive skew). A low hit rate is normal and is not evidence against it.`],
 algo: R_`Weekly check, $n=100$, exit window 50, equal-risk sizing.`,
 fails: R_`False breakouts, crowding at obvious levels, and gaps that jump past the exit.`,
 qa: [['A breakout system wins only 38% of its trades. Is it bad?', R_`Unknown. With an average win of 3 and an average loss of 1 its expectation is $0.38\times3-0.62\times1=+0.52$. Win rate alone says nothing.`]], ref: 'Brock, Lakonishok and LeBaron (1992); Feller, An Introduction to Probability Theory' }],
['kalman', 'Kalman-filter trend', {
 idea: R_`The true price level and its slope are hidden, and we observe them with noise. The filter is the optimal way to update a belief, the same mathematics that tracks aircraft.`,
 steps: [R_`State $x_t=(\px{\ell_t},\sl{g_t})'$, level and slope of the log price:$$x_t=\begin{pmatrix}1&1\\0&1\end{pmatrix}x_{t-1}+w_t,\qquad \px{y_t}=(1\ \ 0)\,x_t+v_t,$$with $w_t\sim N(0,Q)$ and $v_t\sim N(0,\sg R)$.`,
 R_`<b>Predict.</b> $\hat x^-=F\hat x$ and $\sg{\Sigma^-}=F\sg\Sigma F'+Q$.`,
 R_`<b>Update.</b> Try $\hat x=\hat x^-+K(\px y-H\hat x^-)$. The error is $(I-KH)(x-\hat x^-)-Kv$, so its covariance is $\sg{\Sigma}(K)=(I-KH)\sg{\Sigma^-}(I-KH)'+K\sg RK'$.`,
 R_`Minimise its trace. Setting the derivative to zero: $-2\sg{\Sigma^-}H'+2K(H\sg{\Sigma^-}H'+\sg R)=0$, hence$$K=\sg{\Sigma^-}H'(H\sg{\Sigma^-}H'+\sg R)^{-1},\qquad \sg\Sigma=(I-KH)\sg{\Sigma^-}$$`,
 R_`The filter also knows how sure it is. Trade the slope measured in its own uncertainty: $\sl z=\sl{\hat g}/\sqrt{\sg{\Sigma_{gg}}}$, clipped to $[-1,1]$.`],
 algo: R_`Weekly. $\sg R=\tfrac12\sg{\sigma^2}$, level noise $\tfrac12\sg{\sigma^2}$ and slope noise $\sg{\sigma^2}/q^3$ with $q=30$ days. $\sg{\sigma^2}$ is an exponential average of squared returns.`,
 fails: R_`It is optimal only if the model is right: Gaussian noise and known $Q,\sg R$. With constant noise it settles into a fixed-weight filter, which is again a kind of moving average. The elegance is real, the extra information is not.`,
 qa: [['What happens if you set the slope noise very high?', R_`The filter believes the slope changes every day, so it follows the latest noise. Very low noise gives a slope that never turns. This one number does most of the work, so check how sensitive the result is to it.`]], ref: 'Kalman (1960); Harvey, Forecasting, Structural Time Series Models and the Kalman Filter' }],

['g', 'Cross-section: which stocks beat others'],
['mom', 'Cross-sectional momentum (12−1)', {
 idea: R_`Rank stocks by the past year's return, skip the latest month, own the top. One of the most studied effects in finance and the basis of momentum index funds.`,
 steps: [R_`Signal: $\sl{s_i}=\px{P_{i,t-21}}/\px{P_{i,t-252}}-1$. The last month is skipped because short-term returns tend to reverse.`,
 R_`Where does the profit come from? Weight stocks by $\wt{w_i}=\frac1N(\rr{r_{i,t-1}}-\rr{\bar r_{t-1}})$. Then, following Lo and MacKinlay,$$E\Big[\sum_i\wt{w_i}\rr{r_{i,t}}\Big]=\underbrace{\tfrac{N-1}{N^2}\operatorname{tr}\Gamma}_{\text{own autocorrelation}}-\underbrace{\tfrac1{N^2}\big(\mathbf 1'\Gamma\mathbf 1-\operatorname{tr}\Gamma\big)}_{\text{lead–lag between stocks}}+\underbrace{\sg{\sigma^2_\mu}}_{\text{spread of average returns}}$$with $\Gamma_{ij}=\operatorname{Cov}(\rr{r_{i,t-1}},\rr{r_{j,t}})$.`,
 R_`<b>Proof.</b> $E[\rr{r_{i,t-1}}\rr{r_{i,t}}]=\Gamma_{ii}+\mu_i^2$ and $E[\rr{\bar r_{t-1}}\rr{\bar r_t}]=\mathbf 1'\Gamma\mathbf 1/N^2+\bar\mu^2$. Average the first over $i$ and subtract the second: $\operatorname{tr}\Gamma/N-\mathbf 1'\Gamma\mathbf 1/N^2+\frac1N\sum\mu_i^2-\bar\mu^2$. Regroup the trace terms. ∎`,
 R_`So profit can appear with <i>no</i> predictability over time, from the third term alone: some stocks simply have higher average returns. Three stories fit the data: slow reaction to news, herding, and reward for risk.`],
 algo: R_`Monthly. Own the top 20% in equal amounts. In futures mode also short the bottom 20%.`,
 fails: R_`Momentum crashes: after a deep fall the losers rebound hardest and the short side explodes (2009, spring 2020). It also weakens in a small set of similar large companies, which is exactly our 41-stock list.`,
 qa: [['The Arena shows momentum losing on 41 large caps. Does that disprove momentum in India?', R_`No. It says this version, on these stocks, in these years, after these costs, did not work. The evidence in the literature comes from hundreds of stocks including mid caps. It does mean you cannot assume it will work on large caps you happen to follow.`]], ref: 'Jegadeesh and Titman (1993); Lo and MacKinlay (1990); Daniel and Moskowitz (2016)' }],
['h52', '52-week-high momentum', {
 idea: R_`Traders treat the 52-week high as an anchor and hesitate to pay more, even when the news justifies it. Good news near the high is then absorbed slowly.`,
 steps: [R_`Signal: $\sl{s_i}=\px{P_i}/\max_{252}\px{P_i}\le1$.`,
 R_`A simple anchoring model: the fair price is $\px V$, but the market pays $\px P=(1-\theta)\px V+\theta\px A$, with anchor $\px A$ (the old high) and $0<\theta<1$.`,
 R_`Good news lifts $\px V$ above the anchor, so $\px V-\px P=\theta(\px V-\px A)>0$. The gap closes later: the expected drift is $\theta(\px V-\px A)$, which is positive only for stocks whose news pushes them up against the high.`,
 R_`Relation to momentum: $\ln \sl{s}$ is minus the current drawdown. It is high for steady climbers with small falls, so it also favours calm stocks.`],
 algo: R_`Monthly, top 20%, equal amounts.`,
 fails: R_`It has the same crash risk as momentum. In a broad fall nobody is near a high and the ranking turns into a low-volatility ranking.`,
 qa: [['How could you test whether this is more than momentum plus low volatility?', R_`Regress its returns on the returns of those two models. If the intercept is near zero, it adds nothing new.`]], ref: 'George and Hwang (2004), Journal of Finance' }],
['resmom', 'Residual momentum', {
 idea: R_`Ordinary momentum loads up on whatever beta just won. Remove the market's part first and rank only on what the company did itself.`,
 steps: [R_`Regress daily returns on the market: $\rr{r_i}=a_i+\beta_i\rr{r_m}+\varepsilon_i$. Least squares gives $\hat\beta_i=\operatorname{Cov}(\rr{r_i},\rr{r_m})/\operatorname{Var}(\rr{r_m})$.`,
 R_`The past-return ranking contains $\beta_i\rr{R_m}$. If the market rose strongly, high-beta stocks top the list; if it fell, low-beta stocks do. So momentum's beta is time-varying: about $\operatorname{sign}(\rr{R_m})\times(\beta_{top}-\beta_{bottom})$. After a crash that means short high beta just before the rebound.`,
 R_`Use the residual information ratio instead:$$\sl{s_i}=\frac{\sum_{k=t-252}^{t-21}(\rr{r_{i,k}}-\hat\beta_i\rr{r_{m,k}})}{\sqrt{\sum_k\hat\varepsilon_{i,k}^2}}$$The division stops wild stocks from always filling both ends.`],
 algo: R_`Monthly, 252-day regression on the equal-weight market. The original paper uses three factors and 36 months.`,
 fails: R_`Beta estimates are noisy. With only a market factor, sector trends stay in the “residual”, so it can still be one big sector bet.`,
 qa: [['Why divide by the residual volatility?', R_`A stock with 4% daily noise reaches large residual returns by luck alone. The ratio is close to a t-statistic, so it ranks evidence and not size.`]], ref: 'Blitz, Huij and Martens (2011), Journal of Empirical Finance' }],
['rev', 'Short-term reversal', {
 idea: R_`A large seller pushes a price down for a moment and it bounces back. Whoever buys then is paid for providing liquidity. Early statistical arbitrage desks grew from this effect.`,
 steps: [R_`Let the log price be a fair value plus a temporary push: $\px{p_t}=\px{v_t}+x_t$, $\px{v_t}$ a random walk, $x_t=\phi x_{t-1}+u_t$ with $0\le\phi<1$.`,
 R_`Then $\rr{r_t}=\Delta\px{v_t}+x_t-x_{t-1}$ and, writing $\sg{\sigma_x^2}=\operatorname{Var}(x)$,$$\operatorname{Cov}(\rr{r_t},\rr{r_{t-1}})=\sg{\sigma_x^2}(2\phi-1-\phi^2)=-(1-\phi)^2\sg{\sigma_x^2}<0$$Falls tend to be followed by rises.`,
 R_`Signal: $\sl{s_i}=-\rr{R_{i,5d}}/\sg{\sigma_i}$, the last week's fall in units of its own volatility.`,
 R_`The problem is cost. Replacing the whole portfolio weekly means about 50 round trips a year. At $\ct{0.17\%}$ each way that is up to $50\times2\times\ct{0.17\%}=\ct{17\%}$ a year. The gross edge must exceed that.`],
 algo: R_`Weekly, top 20% of losers.`,
 fails: R_`Bad news is not a temporary push: it buys companies that deserve to fall. And the effect belongs to whoever trades cheapest and fastest. In our test the cost takes nearly all of the gross return.`,
 qa: [['Set the share cost to 0 in the Arena and run again. What do you learn?', R_`How much of the result is signal and how much is cost. If it works only at zero cost, the profit goes to brokers, the exchange and tax, or to firms with much lower costs than you.`]], ref: 'Lehmann (1990); Lo and MacKinlay (1990); Nagel (2012)' }],
['lowvol', 'Low volatility', {
 idea: R_`Calm stocks have earned about as much as wild ones, with far less risk. That contradicts the simple idea that more risk brings more return.`,
 steps: [R_`Signal: $\sl{s_i}=-\sg{\hat\sigma_i}$ over 252 days.`,
 R_`Why can it persist? Suppose managers are judged against an index and may not borrow. They maximise $\wt{x}'\alpha-\tfrac\gamma2\wt{x}'\sg\Sigma\wt{x}$ over <i>active</i> weights $\wt x$, so only tracking error counts as risk.`,
 R_`A stock with $\beta=0.6$ and alpha of 2% has tracking error of at least $0.4\,\sg{\sigma_m}\approx6.4\%$. Buying it <i>raises</i> the risk the manager is judged on. The mispricing is visible and still not used by them.`,
 R_`You have no benchmark. For you the relevant risk is total volatility, and there the stock is attractive. This is a real structural advantage of a private investor.`],
 algo: R_`Monthly, calmest 20%, equal amounts.`,
 fails: R_`It lags badly in strong rallies, can become a bet on consumer goods and pharma, and becomes expensive when popular.`,
 qa: [['Low volatility returned 11% against 15% for the benchmark. Is that a failure?', R_`Not by itself. With beta near 0.7 it should earn less in a rising market. Judge it by its skill figure and Sharpe ratio. In our 2019–2026 test these did not beat the benchmark either.`]], ref: 'Baker, Bradley and Wurgler (2011), Financial Analysts Journal' }],
['bab', 'Betting against beta', {
 idea: R_`Many investors want more return but cannot borrow, so they buy high-beta stocks instead. That makes high beta expensive and low beta cheap.`,
 steps: [R_`Investor $k$ maximises $\wt x'(E[\rr r]-\ct{r_f})-\tfrac{\gamma}2\wt x'\sg\Sigma\wt x$ subject to a funding limit $m\,\mathbf 1'\wt x\le1$, with multiplier $\psi$. First-order condition: $E[\rr{r}]-\ct{r_f}=\gamma\sg\Sigma\wt x+\psi$ (constants absorbed into $\psi$).`,
 R_`Aggregate over investors and use the market portfolio as before:$$E[\rr{r_i}]-\ct{r_f}=\psi+\beta_i\,(E[\rr{r_m}]-\ct{r_f}-\psi)$$The line is flatter than CAPM and $\alpha_i=\psi(1-\beta_i)$: positive for low beta, negative for high beta.`,
 R_`Build a market-neutral portfolio: long low beta scaled to beta 1, short high beta scaled to beta 1:$$\rr{r_{BAB}}=\frac{\rr{r_L}-\ct{r_f}}{\beta_L}-\frac{\rr{r_H}-\ct{r_f}}{\beta_H},\qquad E[\rr{r_{BAB}}]=\psi\,\frac{\beta_H-\beta_L}{\beta_L\beta_H}\ge0$$`],
 algo: R_`Monthly. Beta over 252 days, shrunk: $0.6\hat\beta+0.4$. In shares-only mode it simply owns the lowest-beta stocks, without the leverage.`,
 fails: R_`The profit needs leverage on the long side, exactly what most people cannot get cheaply. When funding tightens, everybody in the trade must reduce at the same time.`,
 qa: [['Why shrink beta towards 1?', R_`The stocks with the lowest estimated beta were partly lucky to look so low. Their next beta is on average closer to 1. Without shrinkage the portfolio is not really neutral.`]], ref: 'Black (1972); Frazzini and Pedersen (2014)' }],
['season', 'Same-month seasonality', {
 idea: R_`Stocks that did well in, say, March of past years tend to do well next March: results, festivals, budgets and fund flows repeat every year.`,
 steps: [R_`Model: $\rr{r_{i,t}}=\mu_i+\eta_{i,m(t)}+\varepsilon_{i,t}$, with a fixed effect $\eta_{i,m}$ for month $m$.`,
 R_`Signal: the average return relative to the market in the same calendar month of earlier years, $\sl{s_i}=\frac1Y\sum_y(\rr{r_{i,m,y}}-\rr{\bar r_{m,y}})$.`,
 R_`How reliable is it? With $\operatorname{Var}(\eta)=\sg{\sigma_\eta^2}$ and noise $\sg{\sigma_\varepsilon^2}$, the correlation of signal and next year's return is $\dfrac{\sg{\sigma_\eta^2}}{\sqrt{(\sg{\sigma_\eta^2}+\sg{\sigma_\varepsilon^2}/Y)(\sg{\sigma_\eta^2}+\sg{\sigma_\varepsilon^2})}}$.`,
 R_`Numbers: $\sg{\sigma_\eta}=1\%$, $\sg{\sigma_\varepsilon}=8\%$, $Y=5$ gives about $1/(3.71\times8.06)\approx0.03$. A tiny signal that needs hundreds of stocks to become useful.`],
 algo: R_`Monthly, up to 5 earlier years, at least 2. It changes nearly the whole portfolio every month.`,
 fails: R_`Few years, one observation a year, and high turnover. Any single “this stock always rises in October” story is almost surely luck: with 12 months and 200 stocks there are 2,400 chances to find one.`,
 qa: [['A stock rose in October in 7 of 8 years. How surprising is that?', R_`For a coin the chance is $9/256\approx3.5\%$. Among 2,400 stock-months about 84 would show it by pure luck.`]], ref: 'Heston and Sadka (2008), Journal of Financial Economics' }],

['g', 'Statistical arbitrage'],
['pca', 'PCA statistical arbitrage', {
 idea: R_`Explain each stock by a few common factors, then trade its gap to that explanation. This is the published relative of what statistical-arbitrage desks run on thousands of stocks.`,
 steps: [R_`Standardise returns and find the direction with the largest variance: maximise $v'\sg Cv$ subject to $v'v=1$. The Lagrangian gives $\sg Cv=\lambda v$. So the factors are eigenvectors of the correlation matrix and the eigenvalue is the variance explained.`,
 R_`Tradable eigenportfolios: $\wt{Q_{j,i}}=v_{j,i}/\sg{\sigma_i}$, scaled. The first one is close to the market, the next ones look like sectors.`,
 R_`Regress each stock over 60 days: $\rr{r_i}=\alpha_i+\sum_j\beta_{ij}F_j+\varepsilon_i$, and add up the residuals: $X_k=\sum_{l\le k}\varepsilon_l$.`,
 R_`Model $X$ as Ornstein–Uhlenbeck: $dX=\kappa(m-X)dt+\sg\sigma dW$. Multiply by $e^{\kappa t}$ and integrate:$$X_{t+\Delta}=m(1-e^{-\kappa\Delta})+e^{-\kappa\Delta}X_t+\zeta,\qquad \operatorname{Var}\zeta=\sg{\sigma^2}\,\frac{1-e^{-2\kappa\Delta}}{2\kappa}$$`,
 R_`This is a regression $X_{k+1}=a+bX_k+\zeta$, so $b=e^{-\kappa\Delta}$, $m=\dfrac{a}{1-b}$ and the equilibrium spread is $\sg{\sigma_{eq}}=\sqrt{\operatorname{Var}\zeta/(1-b^2)}$.`,
 R_`Trade the s-score $\sl s=(X-m)/\sg{\sigma_{eq}}$. Buy the stock and short its factors below $-1.25$, do the opposite above $+1.25$, and close near $\mp0.5$. Expected gain from $\sl s$: about $|\sl s|\sg{\sigma_{eq}}(1-e^{-\kappa T})$ in time $T$. It must exceed the round-trip cost of the stock <i>and</i> of its hedge.`],
 algo: R_`Daily. Up to 5 factors, refreshed every 21 days. Only residuals with $1/\kappa<30$ days are traded.`,
 fails: R_`Cost: it turns the book over more than 50 times a year. In the test it has a gross return above cash but costs take more than all of it. The gaps were also far wider when the paper was written. In August 2007 many funds held the same positions and lost together.`,
 qa: [['Why remove factors at all? Why not just buy stocks that fell?', R_`If the whole sector fell for a good reason, nothing is mispriced. Removing factors leaves only the move the sector does not explain, and it hedges market risk.`]], ref: 'Avellaneda and Lee (2010), Quantitative Finance; Khandani and Lo (2007)' }],
['pairs', 'Cointegration pairs trading', {
 idea: R_`Two companies in the same business are tied by a common driver. When their prices drift apart, buy the cheap one and short the dear one. Widely credited to a Morgan Stanley group in the 1980s.`,
 steps: [R_`Each log price contains a random walk: $\px{p_a}=h\,\tau+e_a$ and $\px{p_b}=\tau+e_b$, with $\tau$ a common trend. The spread $z=\px{p_a}-h\px{p_b}=e_a-he_b$ has <i>no</i> trend. That is cointegration.`,
 R_`Estimate $h$ by least squares. Correlation of <i>returns</i> is not the same thing: two series can be highly correlated and still drift apart forever.`,
 R_`Test it. Regress $\Delta z_t=\rho z_{t-1}+u_t$. With no cointegration $\rho=0$. Under that null the t-statistic does not follow the t-distribution, because $z$ is a random walk; it converges to a functional of Brownian motion. For an estimated $h$ the 5% critical value is about $-3.34$ (Engle–Granger), not $-1.65$.`,
 R_`Trade: open at $|\sl z|>2$, close near $0.5$, give up beyond $4$. Profit per round trip is about $(2-0.5)\,\sg{\sigma_z}$ minus four trades' cost.`],
 algo: R_`Pairs are picked every 126 days from the past 252, at most 10, no stock twice. Futures only, since shorting shares overnight is not possible for retail in the cash market.`,
 fails: R_`Many tests: 41 stocks give 1,640 ordered pairs, so at 5% about 80 look cointegrated by luck. And ties break: a merger, a fraud or new regulation makes the gap permanent. The stop at 4 is for that.`,
 qa: [['Your pair is at z = 3.5 and you are losing. Is it now a better trade?', R_`Under the model, yes. But a z of 3.5 is also strong evidence that the model is broken. That is why the exit must be decided before entering.`]], ref: 'Engle and Granger (1987); Gatev, Goetzmann and Rouwenhorst (2006)' }],

['g', 'Market timing: volatility and regimes'],
['voltgt', 'GARCH volatility targeting', {
 idea: R_`Volatility comes in waves and is forecastable. Hold less when it is high. Many institutions run a target like this on top of other models.`,
 steps: [R_`GARCH(1,1): $\rr{r_t}=\sg{\sqrt{h_t}}\,z_t$ and $\sg{h_{t+1}}=\omega+a\rr{r_t^2}+b\sg{h_t}$. Take expectations: the long-run variance is $\sg{V}=\omega/(1-a-b)$, so $a+b<1$ is needed.`,
 R_`Forecast: $E_t[\sg{h_{t+k}}]-\sg V=(a+b)(E_t[\sg{h_{t+k-1}}]-\sg V)$, hence$$E_t[\sg{h_{t+k}}]=\sg V+(a+b)^{k-1}(\sg{h_{t+1}}-\sg V)$$Shocks fade with half-life $\ln\tfrac12/\ln(a+b)$, often weeks.`,
 R_`Fit by maximum likelihood: minimise $\sum_t\big(\ln\sg{h_t}+\rr{r_t^2}/\sg{h_t}\big)$. This works even if $z$ is not normal (quasi-maximum likelihood).`,
 R_`Why scale? With $\rr\mu_t$ and $\sg{\sigma_t}$, the growth-optimal position is $\wt{w_t}=\rr{\mu_t}/\sg{\sigma_t^2}$. If $\rr{\mu_t}$ does not rise when volatility does, exposure should fall. Volatility targeting uses the gentler $\wt{w_t}=\sg{\sigma^*}/\sg{\hat\sigma_t}$.`,
 R_`Its gain over a constant position comes from $\operatorname{Cov}(\wt{w_t},\rr{r_{t+1}})$. If high volatility is followed by proportionally high returns, the gain is zero.`],
 algo: R_`Weekly. Target 15%, refit every 63 days, at most 100% invested (150% with futures).`,
 fails: R_`It sells after the fall and is under-invested in the rebound. When many funds do it together, their selling itself raises volatility.`,
 qa: [['Which claim is well supported: “GARCH predicts risk” or “GARCH predicts return”?', R_`Only the first. See the Volatility tab: the risk forecast beats a simple average. The return forecast built on it is the uncertain step.`]], ref: 'Engle (1982); Bollerslev (1986); Moreira and Muir (2017)' }],
['hmm', 'Hidden-Markov regimes', {
 idea: R_`The market switches between a calm and a turbulent state that nobody can see directly. Infer the state from returns. The algorithm carries the name of Leonard Baum, an early partner of Renaissance's founder. What the firm uses today is secret.`,
 steps: [R_`State $s_t\in\{1,2\}$, $P(s_{t+1}=j\mid s_t=i)=A_{ij}$, and $\rr{r_t}\mid s_t=j\sim N(\mu_j,\sg{\sigma_j^2})$.`,
 R_`<b>Filter</b> (Bayes). Predict $\pi^-_j=\sum_i\pi_iA_{ij}$, then multiply by the likelihood and normalise:$$\pi_{t,j}=\frac{\phi(\rr{r_t};\mu_j,\sg{\sigma_j^2})\,\pi^-_{t,j}}{\sum_l\phi(\rr{r_t};\mu_l,\sg{\sigma_l^2})\,\pi^-_{t,l}}$$`,
 R_`<b>Learning</b> (Baum–Welch). The likelihood contains a sum over all $2^T$ paths. For any distribution $q$ over paths, Jensen gives $\ln L(\theta)\ge E_q[\ln p(r,s\mid\theta)]-E_q[\ln q]$, with equality at $q=p(s\mid r,\theta)$.`,
 R_`So alternate: compute $\gamma_t(j)=P(s_t=j\mid r)$ and $\xi_t(i,j)=P(s_t=i,s_{t+1}=j\mid r)$ by the forward–backward recursion, then maximise:$$\mu_j=\frac{\sum_t\gamma_t(j)\rr{r_t}}{\sum_t\gamma_t(j)},\quad \sg{\sigma_j^2}=\frac{\sum_t\gamma_t(j)(\rr{r_t}-\mu_j)^2}{\sum_t\gamma_t(j)},\quad A_{ij}=\frac{\sum_t\xi_t(i,j)}{\sum_t\gamma_t(i)}$$Each round cannot lower the likelihood.`,
 R_`Regimes last: the expected stay is $\sum_kkA_{jj}^{k-1}(1-A_{jj})=1/(1-A_{jj})$ days.`],
 algo: R_`Weekly. Refit every 63 days on up to 1,500 days. Hold all stocks if the calm state is at least 50% likely for the next day, otherwise cash.`,
 fails: R_`The two states differ in volatility far more reliably than in average return, so it is mostly a volatility timer. Training sees whole paths (smoothing), but trading may use only the filter. Mixing the two is a common form of cheating by accident.`,
 qa: [['In our 8-year test it halved the worst fall, but over the past year it lost to the market. Which do you believe?', R_`Both are what a risk switch does: it avoids long crashes and misses fast rebounds. With one real crash in the sample (2020), eight years hold about one independent test of it.`]], ref: 'Baum et al. (1970); Hamilton (1989); Rabiner (1989)' }],
['volm', 'EWMA, GJR-GARCH and HAR, and how to score them', {
 idea: R_`The Arena also runs a contest between five risk forecasts for the next 5 days. Risk is the one thing here that is clearly predictable.`,
 steps: [R_`<b>EWMA</b> (RiskMetrics): $\sg{h_{t+1}}=0.94\sg{h_t}+0.06\rr{r_t^2}$, a GARCH with $\omega=0$, $a+b=1$. It never returns to a long-run level.`,
 R_`<b>GJR</b>: add $\gamma\rr{r_t^2}\mathbf 1[\rr{r_t}<0]$. Falls raise risk more than rises. Persistence is $a+b+\gamma/2$ because half the shocks are negative.`,
 R_`<b>HAR</b>: regress next week's variance on yesterday's, last week's and last month's. Three simple averages imitate slowly fading memory.`,
 R_`<b>Scoring.</b> True variance is never seen, only a noisy stand-in $\sg{\tilde\sigma^2}$ with $E[\sg{\tilde\sigma^2}]=\sg{\sigma^2}$. A score is safe if the true variance still wins on average. QLIKE is:$$L=\frac{\sg{\tilde\sigma^2}}{\sg h}-\ln\frac{\sg{\tilde\sigma^2}}{\sg h}-1$$`,
 R_`<b>Proof.</b> $\partial_hE[L]=-\sg{\sigma^2}/\sg{h^2}+1/\sg h=0$ exactly at $\sg h=\sg{\sigma^2}$, and noise in $\sg{\tilde\sigma^2}$ only adds a constant. ∎`,
 R_`<b>Diebold–Mariano.</b> Let $d_t=L^{A}_t-L^{B}_t$. Then $\bar d/\sqrt{\widehat{\operatorname{Var}}(\bar d)}$ is about $N(0,1)$ if both are equally good, with a variance that allows for autocorrelation.`],
 algo: R_`Non-overlapping 5-day windows; parameters refitted every 63 days on past data only.`,
 fails: R_`Daily returns are a crude measure of risk. With 5-minute data the differences would be clearer.`,
 qa: [['Why not score with the average squared error?', R_`It is also safe in theory, but a few crash days dominate the sum. QLIKE compares ratios, so ordinary weeks count too.`]], ref: 'Patton (2011); Corsi (2009); Glosten, Jagannathan and Runkle (1993)' }],

['g', 'Portfolio construction'],
['minvar', 'Minimum variance with Ledoit–Wolf shrinkage', {
 idea: R_`Expected returns are nearly impossible to estimate, risks are easier. So ignore returns and find the least risky mix.`,
 steps: [R_`Minimise $\wt w'\sg\Sigma\wt w$ with $\mathbf 1'\wt w=1$. The Lagrangian gives $2\sg\Sigma\wt w=\lambda\mathbf 1$, so$$\wt w=\frac{\sg{\Sigma^{-1}}\mathbf 1}{\mathbf 1'\sg{\Sigma^{-1}}\mathbf 1}$$`,
 R_`The danger is the inverse. For $N$ stocks and $T$ days of pure noise, sample eigenvalues spread over $(1\pm\sqrt{N/T})^2$ (Marchenko–Pastur) although all true ones are 1. For $N=200$, $T=252$ that is 0.01 to 3.6. The optimiser puts most money where the error is largest.`,
 R_`Shrink: $\sg{\Sigma^*}=(1-\phi)\sg S+\phi\nu I$, with $\nu$ the average variance. Minimise $E\|\sg{\Sigma^*}-\sg\Sigma\|^2=(1-\phi)^2b^2+\phi^2a^2$, where $b^2=E\|\sg S-\sg\Sigma\|^2$ is the noise and $a^2=\|\sg\Sigma-\nu I\|^2$. Then$$\phi=\frac{b^2}{a^2+b^2}$$Both can be estimated from the data. More noise, more shrinkage.`,
 R_`Add $\wt w\ge0$ and solve numerically by projected gradient steps. The no-short rule itself works like extra shrinkage.`],
 algo: R_`Monthly, 252 days. The shrinkage code agrees with scikit-learn's to all printed digits.`,
 fails: R_`It crowds into a few calm stocks, and yesterday's calm can be tomorrow's surprise. Its return target is nothing at all.`,
 qa: [['Why does the best-looking optimised portfolio often do worse than equal weights?', R_`Optimisation maximises estimation error too. DeMiguel and co-authors showed that 14 optimised strategies did not consistently beat $1/N$ out of sample.`]], ref: 'Markowitz (1952); Ledoit and Wolf (2004); DeMiguel, Garlappi and Uppal (2009)' }],
['erc', 'Risk parity', {
 idea: R_`Give every holding the same share of total risk. Bridgewater's All Weather fund made the idea famous, across asset classes and with leverage.`,
 steps: [R_`Portfolio risk $\sg\sigma(\wt w)=\sqrt{\wt w'\sg\Sigma\wt w}$ doubles when $\wt w$ doubles, so by Euler's theorem it splits exactly: $\sg\sigma=\sum_i\wt{w_i}\,\partial\sg\sigma/\partial\wt{w_i}=\sum_i\dfrac{\wt{w_i}(\sg\Sigma\wt w)_i}{\sg\sigma}$.`,
 R_`Ask for equal parts: $\wt{w_i}(\sg\Sigma\wt w)_i=c$ for all $i$.`,
 R_`This is the solution of a convex problem: minimise $\tfrac12x'\sg\Sigma x-\tfrac1N\sum_i\ln x_i$. The gradient is $(\sg\Sigma x)_i-\tfrac1{Nx_i}=0$, which is exactly $x_i(\sg\Sigma x)_i=\tfrac1N$. Convex, so the answer is unique. Then scale to sum 1.`,
 R_`Solve one coordinate at a time. $\sg{\Sigma_{ii}}x_i^2+c_ix_i-\tfrac1N=0$, with $c_i=\sum_{j\ne i}\sg{\Sigma_{ij}}x_j$:$$x_i=\frac{-c_i+\sqrt{c_i^2+4\sg{\Sigma_{ii}}/N}}{2\sg{\Sigma_{ii}}}$$`],
 algo: R_`Monthly, Ledoit–Wolf covariance over 252 days.`,
 fails: R_`Within one stock market everything shares the same main risk, so it ends close to inverse-volatility weights and close to the benchmark. The idea shines only with assets that differ: shares, bonds, gold.`,
 qa: [['When is risk parity also the best Sharpe portfolio?', R_`When all assets have the same Sharpe ratio and all pairs have the same correlation. Without that belief it is a robust compromise, not an optimum.`]], ref: 'Maillard, Roncalli and Teïletche (2010)' }],
['hrp', 'Hierarchical risk parity', {
 idea: R_`Avoid inverting the matrix at all. Group similar stocks in a tree, then divide money between branches.`,
 steps: [R_`Turn correlation into distance: $d_{ij}=\sqrt{\tfrac12(1-\rho_{ij})}$. For standardised series, $\|x-y\|^2=2T(1-\rho)$, so $d$ is proportional to a Euclidean distance and is a true metric.`,
 R_`Compare whole rows, $\tilde d_{ij}=\|d_{i\cdot}-d_{j\cdot}\|$, and join the closest clusters step by step (single linkage). Order the stocks as in the tree.`,
 R_`Cut the list in half again and again. Inside a half use inverse-variance weights, with variance $\sg{V}=\tilde w'\sg\Sigma\tilde w$.`,
 R_`Split between halves with $\alpha=1-\dfrac{\sg{V_1}}{\sg{V_1}+\sg{V_2}}$. This is the minimum-variance split of two <i>uncorrelated</i> assets: minimise $\alpha^2\sg{V_1}+(1-\alpha)^2\sg{V_2}$ to get $\alpha=\sg{V_2}/(\sg{V_1}+\sg{V_2})$. ∎`],
 algo: R_`Monthly, 252 days.`,
 fails: R_`It ignores correlation between halves, the cut is by count and not by cluster, and single linkage makes long chains. The published advantage comes mostly from simulations.`,
 qa: [['Which assumption makes the split formula wrong in a crash?', R_`Zero correlation between the halves. In a crash correlations rise towards 1, and the split then no longer minimises variance.`]], ref: 'López de Prado (2016), Journal of Portfolio Management' }],
['bl', 'Black–Litterman', {
 idea: R_`Start from what the market believes, then tilt towards your views in proportion to your confidence. Developed at Goldman Sachs.`,
 steps: [R_`Ask which returns would make the market portfolio optimal. From $\max\wt w'\pi-\tfrac\delta2\wt w'\sg\Sigma\wt w$: $\pi=\delta\sg\Sigma\wt{w_{mkt}}$.`,
 R_`Prior: $\mu\sim N(\pi,\tau\sg\Sigma)$. Views: $\sl q=P\mu+e$, $e\sim N(0,\Omega)$.`,
 R_`Multiply the two normal densities and collect terms in $\mu$. The posterior mean is$$\hat\mu=\big[(\tau\sg\Sigma)^{-1}+P'\Omega^{-1}P\big]^{-1}\big[(\tau\sg\Sigma)^{-1}\pi+P'\Omega^{-1}\sl q\big]$$`,
 R_`By the matrix inversion lemma this equals $\hat\mu=\pi+\tau\sg\Sigma P'(P\tau\sg\Sigma P'+\Omega)^{-1}(\sl q-P\pi)$: the prior plus a gain times the surprise. It is the Kalman update again.`,
 R_`Here each stock has one view from momentum, sized by Grinold's rule: $\sl{q_i}-\pi_i=IC\cdot\sg{\sigma_i}\cdot \sl{z_i}$.`],
 algo: R_`Monthly. Equal weights stand in for the market, $\delta=3$, $\tau=0.05$, $\Omega=\tau\operatorname{diag}\sg\Sigma$, assumed IC 5%, no shorts.`,
 fails: R_`It can only spread a view well; it cannot make a bad view good. Here the view is momentum, so it fails when momentum fails. $\tau$ and $\Omega$ are partly taste.`,
 qa: [['What happens as your confidence goes to zero?', R_`$\Omega\to\infty$, so $\hat\mu\to\pi$ and you hold the market. That is the right default for someone without information.`]], ref: 'Black and Litterman (1992), Financial Analysts Journal' }],

['g', 'Machine learning'],
['ridge', 'Ridge regression on many signals', {
 idea: R_`Let the data choose how to weigh nine signals. Linear models like this are the workhorse of quantitative equity.`,
 steps: [R_`Target: next month's return rank among all stocks, scaled to $[-1,1]$. Features: nine ranks, listed in the Arena. Ranks remove outliers and market direction.`,
 R_`Minimise $\|y-X\wt b\|^2+\lambda n\|\wt b\|^2$. Gradient zero: $\wt{\hat b}=(X'X+\lambda nI)^{-1}X'y$.`,
 R_`It is Bayesian too: with $\wt b\sim N(0,\sg{\sigma_b^2})$ and noise $\sg{\sigma^2}$, the most likely $\wt b$ is the same formula with $\lambda n=\sg{\sigma^2}/\sg{\sigma_b^2}$. Weak signals need strong shrinkage.`,
 R_`Along each principal direction with singular value $d_j$ the coefficient is multiplied by $\dfrac{d_j^2}{d_j^2+\lambda n}$. Directions with little data are switched off first.`,
 R_`How much skill is possible? With rank IC of $0.03$ the explained variance is $0.03^2\approx0.1\%$. Grinold's law $IR\approx IC\sqrt{BR}$ says it still pays if you make many independent bets.`],
 algo: R_`Refit every 63 days on all earlier dates. Training stops 21 days plus the trading delay before the decision day (purging), so no label overlaps the future.`,
 fails: R_`Overlapping labels and correlated stocks make the true sample much smaller than the row count. 41 stocks give little breadth: that is the weak point here, not the algorithm.`,
 qa: [['The model trains on about 19,000 rows. Why is the effective sample far smaller?', R_`Rows a week apart share most of a 21-day label, and stocks move together. There are only about 90 independent months in the whole test.`]], ref: 'Hoerl and Kennard (1970); Grinold and Kahn, Active Portfolio Management' }],
['gbdt', 'Gradient-boosted trees', {
 idea: R_`Add many small decision trees, each correcting the remaining error. It finds interactions, such as “reversal works only when volume is high”.`,
 steps: [R_`Build $F_M(x)=\sum_m\eta f_m(x)$. At each step we want the change of $F$ that lowers the loss fastest: the negative gradient $-\partial L/\partial F(x_i)$. For squared loss it is the residual $g_i=y_i-F(x_i)$.`,
 R_`Fit a tree to the residuals. In a leaf with $n$ rows and penalty $\lambda$, minimise $\sum(g_i-v)^2+\lambda v^2$: the best value is $v=\dfrac{\sum g_i}{n+\lambda}$.`,
 R_`Choose the split with the largest drop in squared error:$$\text{Gain}=\frac{G_L^2}{n_L}+\frac{G_R^2}{n_R}-\frac{G^2}{n}$$where $G$ is the sum of residuals. (Expand $\sum(g-\bar g)^2=\sum g^2-G^2/n$; the first part cancels.)`,
 R_`Small steps ($\eta=0.05$), random halves of the rows and at least 1% of rows in each leaf keep it from memorising.`],
 algo: R_`60 trees of depth 3 on the same nine ranks and the same purged training as ridge.`,
 fails: R_`With so little signal, flexibility mostly fits noise. If the trees don't beat ridge clearly, prefer ridge.`,
 qa: [['Trees gave 13% a year. Fifty random portfolios averaged 11%, with most between 5% and 15%. Is that a win?', R_`Not yet: 13% lies inside the random range. Look at the rank IC and its t: about 0.03 with t near 1.4. Encouraging, not proven.`]], ref: 'Friedman (2001); Gu, Kelly and Xiu (2020)' }],
['mlp', 'Neural network', {
 idea: R_`Layers of weighted sums and bends can approximate any smooth function. Here: 9 inputs, 16 and 8 hidden units, one output.`,
 steps: [R_`Forward: $a^{l+1}=\tanh(W^la^l+b^l)$, with a linear output $\sl{\hat y}$.`,
 R_`Backward: define $\delta^l=\partial L/\partial z^l$, with $z$ the input of a layer. By the chain rule $\delta^{out}=\sl{\hat y}-y$, $\delta^{l}=(W^{l\prime}\delta^{l+1})\odot(1-(a^l)^2)$ and $\partial L/\partial W^l=\delta^{l+1}a^{l\prime}$. One backward pass costs about as much as one forward pass.`,
 R_`Adam step: $m\leftarrow0.9m+0.1g$, $v\leftarrow0.999v+0.001g^2$, $\wt W\leftarrow\wt W-\eta\,\hat m/(\sqrt{\hat v}+\epsilon)$. The hats divide by $1-0.9^t$ and $1-0.999^t$, because both averages start at zero.`,
 R_`Average several networks with different random starts. If each has error variance $\sg v$ and pairwise correlation $\rho$, the average has $\sg v\big(\rho+\tfrac{1-\rho}K\big)$: only the independent part disappears.`],
 algo: R_`3 networks, 6 passes over the data, refit every 63 days, same purging.`,
 fails: R_`Results depend on the random seed, a warning sign in itself. Big firms train on millions of rows and thousands of features. The architecture is public; their data is the advantage.`,
 qa: [['Your network has Sharpe 2 in training and 0.3 in testing. What should you do?', R_`Believe the 0.3. Then don't tune until the test number rises: after that the test set has become training data.`]], ref: 'Rumelhart, Hinton and Williams (1986); Kingma and Ba (2015); Gu, Kelly and Xiu (2020)' }],

['g', 'Combining and judging'],
['combo', 'Blending signals and the fundamental law', {
 idea: R_`Large quant firms rarely rely on one model. They combine many weak, different ones.`,
 steps: [R_`Average $K$ strategies, each with Sharpe $S$ and pairwise correlation $\rho$. The mean stays the same and the variance shrinks:$$S_K=\frac{S\sqrt K}{\sqrt{1+(K-1)\rho}}\ \xrightarrow{K\to\infty}\ \frac{S}{\sqrt\rho}$$With $S=0.3$, $\rho=0.1$ and many signals: $0.95$. With $\rho=0.8$: only $0.34$.`,
 R_`<b>Fundamental law.</b> Bet $\wt{w_i}\propto\sl{\alpha_i}/\sg{\sigma_i^2}$ with $\sl{\alpha_i}=IC\,\sg{\sigma_i}\sl{z_i}$. The information ratio squared is $\sum_iE[\sl{\alpha_i}^2]/\sg{\sigma_i^2}=IC^2\,E[\sl{z}^2]\,N$, so$$IR=IC\sqrt{BR}$$with $BR$ the number of <i>independent</i> bets a year.`,
 R_`What it means for you: with $IC=0.03$, a firm making 100,000 independent bets a year gets $IR\approx9.5$ in theory; you with 40 bets get $0.19$. You cannot win on breadth. You must either have a much higher IC on a few companies you truly know, or simply own the market cheaply.`],
 algo: R_`Equal-weight average of the ranks of 12−1 momentum, 52-week high, residual momentum and low volatility.`,
 fails: R_`The first three are close cousins, so $\rho$ is high and the blend diversifies little.`,
 qa: [['Why equal weights instead of the weights that worked best in the past?', R_`Estimated weights carry estimation error. When signals are similarly good, equal weights often win out of sample. This is known as the forecast combination puzzle.`]], ref: 'Grinold (1989); Bates and Granger (1969)' }],
['judge', 'Is it skill or luck? The statistics of the Arena', {
 idea: R_`The most important section. Most published and sold strategies fail these tests.`,
 steps: [R_`<b>Skill series.</b> $a_t=(\rr{r_p}-\ct{r_f})-\hat\beta(\rr{r_b}-\ct{r_f})$. All tests below run on $a_t$, so market direction cannot help a model.`,
 R_`<b>t-statistic.</b> $t=\bar a/\sqrt{\hat V/n}$ with the Newey–West variance $\hat V=\hat\gamma_0+2\sum_{k=1}^{10}\big(1-\tfrac{k}{11}\big)\hat\gamma_k$, which allows for autocorrelation. Rule of thumb: $t\approx S\sqrt{\text{years}}$. A Sharpe of $0.5$ needs $(2/0.5)^2=16$ years to reach $t=2$.`,
 R_`<b>Fat tails.</b> The standard error of a daily Sharpe $\hat S$ with skewness $g_3$ and kurtosis $g_4$ is$$\sg{\operatorname{se}}(\hat S)=\sqrt{\frac{1-g_3\hat S+\frac{g_4-1}4\hat S^2}{n-1}}$$The probabilistic Sharpe ratio is $\Phi\big((\hat S-S_0)/\sg{\operatorname{se}}\big)$.`,
 R_`<b>Many tries.</b> The best of $N$ worthless models still looks good. The expected maximum of $N$ standard normals is about $(1-\gamma_E)\Phi^{-1}(1-\tfrac1N)+\gamma_E\Phi^{-1}(1-\tfrac1{Ne})$ with $\gamma_E=0.577$. For 24 models it is about 2. Set $S_0$ to this times $1/\sqrt{n-1}$: that is the <b>deflated</b> Sharpe ratio. We use the spread expected under no skill; the original paper uses the measured spread between trials.`,
 R_`<b>Reality check.</b> Resample the days in random blocks 500 times, with every model's mean set to zero, and record the best model's statistic each time. The share of samples that beat the real best is the p-value. Blocks keep volatility waves intact.`,
 R_`<b>Probability of overfitting.</b> Cut the test into 10 blocks. For each of the 252 ways to choose 5, pick the best model on those 5 and look up its rank on the other 5. PBO is the share of cases where it lands in the lower half. Near 50% means that picking winners is a coin toss.`],
 algo: R_`Edge: deflated Sharpe above 95% and both halves positive. Promising: $t>2$ and both halves positive.`,
 fails: R_`Correlated models count as separate tries, which is strict. And the true number of tries includes all you tried earlier and all that others published. No statistic repairs a biased data set, such as our list of survivors.`,
 qa: [['A seller shows a back-test with Sharpe 1.5 over 3 years, chosen from 200 versions. Impressed?', R_`Luck alone gives the best of 200 a t of about 2.75, which is a Sharpe of $2.75/\sqrt3\approx1.6$ over 3 years. The result is below what pure noise produces.`], ['Nothing passed in the Arena. Are the tests too strict?', R_`They have limited power: over 8 years only a skill Sharpe near 1.3 is confirmed. Weaker real effects would be missed. But the cost of a false belief is your money, and the cost of doubt is holding the market.`]], ref: 'White (2000); Bailey and López de Prado (2014); Harvey, Liu and Zhu (2016)' }],

['g', 'Trading like a professional'],
['kelly', 'Kelly sizing and the risk of ruin', {
 idea: R_`How much to bet matters more than what to bet on. Too much ruins even a good idea.`,
 steps: [R_`With a fraction $\wt f$ of capital in an asset with excess return $\rr\mu$ and volatility $\sg\sigma$, wealth above cash grows at rate $g(\wt f)=\wt f\rr\mu-\tfrac12\wt{f^2}\sg{\sigma^2}$.`,
 R_`$g'(\wt f)=0$ gives $\wt{f^*}=\rr\mu/\sg{\sigma^2}$, and $g(\wt{f^*})=\rr{\mu^2}/2\sg{\sigma^2}=S^2/2$. At twice Kelly, $g=0$: all the risk and none of the growth.`,
 R_`Half Kelly keeps $\tfrac12-\tfrac18=\tfrac38$ out of $\tfrac12$, which is 75% of the growth at half the volatility.`,
 R_`<b>Drawdown.</b> $\ln$ wealth is a Brownian motion with drift $g$ and variance rate $\wt{f^2}\sg{\sigma^2}$. $e^{-\theta\ln W}$ is a martingale for $\theta=2g/(\wt{f^2}\sg{\sigma^2})$. By optional stopping the chance of ever falling to $1-d$ of the start is$$P=(1-d)^{\theta},\qquad \theta=\frac{2\rr\mu}{\wt f\sg{\sigma^2}}-1$$At full Kelly $\theta=1$: a 50% chance of once being down 50%. At half Kelly $\theta=3$: 12.5%.`],
 algo: R_`The “Your edge” tab computes these for your numbers.`,
 fails: R_`$\rr\mu$ is a guess, and people guess high. Prices also gap, so the real tail is fatter than this formula.`,
 qa: [['You believe 10% excess return at 30% volatility, but the truth is 4%. What if you bet full Kelly on your belief?', R_`You bet $0.10/0.09=1.11$; correct is $0.44$. You are at 2.5 times Kelly, so growth is negative even though the idea was good.`]], ref: 'Kelly (1956); Thorp (2006)' }],
['exec', 'Market impact and optimal execution', {
 idea: R_`Large orders move prices. Firms spend heavily on hiding and slicing them. Your orders are small, which is an advantage worth using.`,
 steps: [R_`<b>Square-root law</b> (empirical): $\ct I\approx Y\,\sg{\sigma_d}\sqrt{Q/V}$, with $Q$ the order, $V$ the daily volume and $Y$ near 1. Four times the size costs twice as much per share.`,
 R_`<b>Capacity.</b> With $\rr\alpha$ the edge per trade, profit is $Q(\rr\alpha-\ct{k\sqrt Q})$. It is largest at $\sqrt Q=\dfrac{2\rr\alpha}{3\ct k}$, and beyond $\sqrt Q=\rr\alpha/\ct k$ the edge is gone. Big funds cannot use small edges in small stocks; you can.`,
 R_`<b>Almgren–Chriss.</b> Sell $X$ over time $T$. Speed costs $\ct\eta\dot x^2$, waiting risks $\lambda\sg{\sigma^2}x^2$. Minimise $\int_0^T(\ct\eta\dot x^2+\lambda\sg{\sigma^2}x^2)\,dt$.`,
 R_`Euler–Lagrange: $\ddot x=\kappa^2x$ with $\kappa^2=\lambda\sg{\sigma^2}/\ct\eta$. With $x(0)=X$ and $x(T)=0$:$$x(t)=X\,\frac{\sinh\kappa(T-t)}{\sinh\kappa T}$$For $\lambda\to0$ this is a straight line, equal slices through the day.`],
 algo: R_`The Arena's back-tests use a flat cost per trade, which is right for small orders. Check your size in “Your edge”.`,
 fails: R_`$Y$ varies by market, and impact is worst when you most need to leave. In stocks that hit circuit limits you may not get out at all.`,
 qa: [['Why does impact not enter a small investor’s back-test?', R_`₹5 lakh in a stock trading ₹100 crore a day is 0.05% of volume. The formula gives about $2\%\times\sqrt{0.0005}\approx0.045\%$, inside the slippage already assumed.`]], ref: 'Almgren and Chriss (2001); Tóth et al. (2011)' }],
['mm', 'Market making: Avellaneda–Stoikov', {
 idea: R_`Firms like Citadel Securities and Jane Street quote a buying and a selling price all day and earn the gap. The danger is being left with stock when the price moves.`,
 steps: [R_`The mid price follows $dS=\sg\sigma dW$. An order at distance $\delta$ from the mid is filled at rate $\Lambda(\delta)=Ae^{-k\delta}$. The dealer maximises $E[-e^{-\gamma W_T}]$.`,
 R_`Holding $q$ shares until $T$ without trading is worth $-e^{-\gamma x}\,e^{-\gamma qS}\,e^{\frac12\gamma^2q^2\sg{\sigma^2}(T-t)}$ (mean of a log-normal).`,
 R_`<b>Reservation price:</b> the price at which gaining or losing one share changes nothing. Compare $q$ and $q\pm1$ and average the two sides:$$\px r=S-q\gamma\sg{\sigma^2}(T-t)$$Long inventory: quote lower to sell sooner.`,
 R_`<b>Best distance.</b> For one side, maximise $\Lambda(\delta)\,(1-e^{-\gamma(\delta-c)})$, with $c$ the inventory cost. The derivative gives $\delta-c=\tfrac1\gamma\ln(1+\tfrac\gamma k)$. Summing both sides:$$\px{\delta^a}+\px{\delta^b}=\gamma\sg{\sigma^2}(T-t)+\frac2\gamma\ln\Big(1+\frac\gamma k\Big)$$The first part pays for risk, the second is the monopoly margin per trade.`],
 algo: R_`Simulated in “Your edge”: 400 days, $\sg\sigma=2$, $\gamma=0.1$, $k=1.5$, $A=140$, as in the paper.`,
 fails: R_`Informed traders. If those who trade with you know more, each fill is bad news (adverse selection) and the model has none of it. Speed decides who escapes. This is not a game for a retail connection.`,
 qa: [['What should you, a patient investor, take from this model?', R_`Be the one who is paid: use limit orders in quiet moments, and avoid market orders in thin stocks, where the spread you pay is their income.`]], ref: 'Avellaneda and Stoikov (2008), Quantitative Finance' }]
];
function mdLive(id) {
  const r = typeof arRes === 'function' && arRes(); if (!r) return ''; const s = r.stats.find(x => x.id === id); if (s) return `<div class="box live"><b>In the Arena</b> (${esc(r.meta.label)}, ${r.from} to ${r.to}): ${arP(s.cagr)} a year after costs, skill ${arP(s.alpha)} a year, t = ${arN(s.t, 1)}. ${arBadge(s.verdict)} <a href="#arena" data-mdgo="${id}">See the test</a></div>`;
  if (id === 'volm') { const v = r.vol || (AR.ref && AR.ref.sets[AR.opt.kind + '_LO'] || {}).vol; if (v) return `<div class="box live"><b>In the Arena:</b> the best risk forecast is ${esc(v.rows.find(x => x.id === v.best).name)}. <a href="#arena" data-mdgo="@vol">See the contest</a></div>` }
  if (id === 'judge') return `<div class="box live"><b>In the Arena:</b> chance that the best model is luck ${r.rc ? arU(r.rc.p) : '—'}, probability of overfitting ${r.pbo ? arU(r.pbo.pbo) : '—'}.</div>`; if (['kelly', 'exec', 'mm'].includes(id)) return `<div class="box live"><a href="#arena" data-mdgo="@edge">Try it with your numbers</a></div>`; return ''
}
function mdSection([id, title, d]) {
  return `<h2 id="md-${id}">${title}</h2><p>${mdT(d.idea)}</p>${mdLive(id)}<h3>Derivation</h3><ol class="st">${d.steps.map(s => `<li>${mdT(s)}</li>`).join('')}</ol>
  <div class="box"><b>In the code.</b> ${mdT(d.algo)}</div><div class="fail"><b>Where it breaks.</b> ${mdT(d.fails)}</div>${d.qa.map(q => `<details><summary>${mdT(q[0])}</summary><p>${mdT(q[1])}</p></details>`).join('')}<p class="muted small">Source: ${esc(d.ref)}</p>`
}
function mdTypeset() { const go_ = f => $$('#tab-mderiv [data-tex]').forEach(f); iqKatex().then(() => { const mac = mdMacros(); go_(el => { if (el.dataset.done) return; try { katex.render(el.dataset.tex, el, { displayMode: el.tagName === 'DIV', throwOnError: false, macros: Object.assign({}, mac) }); el.dataset.done = 1 } catch (e) { el.textContent = el.dataset.tex } }); if (MD.at) { const t = document.getElementById('md-' + MD.at); if (t) t.scrollIntoView(); MD.at = null } }).catch(() => go_(el => { el.textContent = el.dataset.tex; el.style.fontFamily = 'JetBrains Mono,monospace' })) }
function renderMDeriv() {
  const el = $('#tab-mderiv'); if (!el) return; if (typeof arLoadRef === 'function') arLoadRef(); const c = mdCol(), secs = MD_DOC.filter(x => x[0] !== 'g');
  const key = [['px', 'prices'], ['rr', 'returns'], ['sg', 'risk'], ['wt', 'weights and positions'], ['sl', 'signals'], ['ct', 'cash rate and costs']].map(k => `<span style="color:${c[k[0]]}">■ ${k[1]}</span>`).join('');
  el.innerHTML = `<div class="phead"><div><h1>Model Derivations</h1><p class="sub">${SUBS.mderiv}</p></div></div><div class="iq md"><div class="mdnav"><select id="mdSel" aria-label="Jump to a model"><option value="">Jump to a model…</option>${(() => { let o = '', open = false; MD_DOC.forEach(x => { if (x[0] === 'g') { o += (open ? '</optgroup>' : '') + `<optgroup label="${x[1]}">`; open = true } else o += `<option value="${x[0]}">${x[1]}</option>` }); return o + '</optgroup>' })()}</select></div>
  <div class="doc"><nav class="toc" aria-label="Models">${MD_DOC.map(x => x[0] === 'g' ? `<div class="tg">${x[1]}</div>` : `<a href="#mderiv" data-mdto="${x[0]}">${x[1]}</a>`).join('')}</nav><article class="art"><p>Read a derivation, open its question, answer before you look, then check the model’s real test. Colours mean the same in every equation:</p><div class="key">${key}</div>${secs.map(mdSection).join('')}</article></div></div>`;
  const to = id => { const t = document.getElementById('md-' + id); if (t) t.scrollIntoView({ behavior: 'smooth' }) }; $$('#tab-mderiv [data-mdto]').forEach(a => a.onclick = e => { e.preventDefault(); to(a.dataset.mdto) }); const s = $('#mdSel'); if (s) s.onchange = () => { if (s.value) to(s.value) };
  $$('#tab-mderiv [data-mdgo]').forEach(a => a.onclick = e => { e.preventDefault(); const v = a.dataset.mdgo; if (v[0] === '@') AR.sub = v.slice(1); else { AR.sub = 'model'; AR.sel = v } go('arena') }); mdTypeset()
}
addTab('mderiv', '∂', 'Model Derivations', 'arena', renderMDeriv);
