import { PageHero } from '../components/sections/PageHero';
import { FeatureComparison } from '../components/pricing/FeatureComparison';
import { PricingCard } from '../components/pricing/PricingCard';
import { Badge } from '../components/ui';
import { Icon } from '../icons';
import { COMPARISON_ROWS, PRICING_CONFIG } from '../config/pricing';
import { CtaSection } from './home/CtaSection';
import './home/home.css';
import './public.css';

export function PricingPage() {
  const { plans, finalized, currencySymbol, period } = PRICING_CONFIG;
  return (
    <>
      <PageHero
        badge="Pricing"
        title="Plans for every stage"
        description="Pricing is not decided yet. What you see here is the shape of the plans, with nothing committed and nothing charged."
      />

      <section className="section" style={{ paddingTop: 'var(--space-6)' }} aria-labelledby="plans-title">
        <div className="container">
          {!finalized && (
            <div className="notice" role="note">
              <Icon name="info" size={20} />
              <p><strong>Pricing is not final.</strong> The prices and limits below are placeholders that can change. UGENTIX is still in the planning and design phase, so no plan can be purchased yet.</p>
            </div>
          )}
          <h2 id="plans-title" className="sr-only">Plans</h2>
          <div className="plans">
            {plans.map((plan) => (
              <PricingCard key={plan.id} plan={plan} currencySymbol={currencySymbol} period={period} finalized={finalized} />
            ))}
          </div>
        </div>
      </section>

      <section className="section section--white" aria-labelledby="compare-title">
        <div className="container">
          <div className="section__head">
            <Badge tone="info">Compare</Badge>
            <h2 id="compare-title" style={{ marginTop: 'var(--space-3)' }}>Feature comparison</h2>
            <p>"TBD" means the limit has not been decided. "Planned" means the feature is not part of the first version.</p>
          </div>
          <FeatureComparison plans={plans} rows={COMPARISON_ROWS} />
        </div>
      </section>

      <CtaSection />
    </>
  );
}
