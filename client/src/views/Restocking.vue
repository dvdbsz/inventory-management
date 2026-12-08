<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card budget-card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
        </div>
        <div class="budget-body">
          <div class="budget-amount">{{ currencySymbol }}{{ formatMoney(budget) }}</div>
          <input
            v-model.number="budget"
            type="range"
            class="budget-slider"
            :min="0"
            :max="maxBudget"
            :step="step"
            :disabled="maxBudget === 0"
            :style="{ '--fill': sliderFill + '%' }"
            :aria-label="t('restocking.budget')"
          />
          <div class="slider-scale">
            <span>{{ currencySymbol }}{{ formatMoney(0) }}</span>
            <span>{{ t('restocking.maxBudget', { amount: currencySymbol + formatMoney(maxBudget) }) }}</span>
          </div>
          <p class="hint">{{ t('restocking.budgetHint') }}</p>
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.totalCost') }}</div>
          <div class="stat-value">{{ currencySymbol }}{{ formatMoney(totalCost) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ currencySymbol }}{{ formatMoney(remainingBudget) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }}</h3>
        </div>

        <div v-if="allocations.length === 0" class="empty-state">{{ t('restocking.empty') }}</div>
        <div v-else class="table-container">
          <p v-if="orderedItems.length === 0" class="hint padded">{{ t('restocking.emptyBudget') }}</p>
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.name') }}</th>
                <th>{{ t('restocking.table.shortfall') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineCost') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
                <th>{{ t('restocking.table.coverage') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in allocations" :key="item.sku" :class="{ unfunded: item.coverage === 'none' }">
                <td><strong>{{ item.sku }}</strong></td>
                <td>{{ translateProductName(item.name) }}</td>
                <td>{{ item.shortfall }}</td>
                <td><strong>{{ item.quantity }}</strong></td>
                <td>{{ currencySymbol }}{{ formatMoney(item.unit_cost) }}</td>
                <td>{{ currencySymbol }}{{ formatMoney(item.line_cost) }}</td>
                <td>{{ t('orders.leadTimeDays', { days: item.lead_time_days }) }}</td>
                <td>
                  <span :class="['badge', coverageClass(item.coverage)]">
                    {{ t(`restocking.coverage.${item.coverage}`) }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="allocations.length > 0" class="shortfall-note">{{ t('restocking.shortfallNote') }}</div>

        <div class="order-actions">
          <button
            class="btn-primary"
            :disabled="orderedItems.length === 0 || submitting || alreadySubmitted"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.submitting') : t('restocking.placeOrder') }}
          </button>
          <span v-if="successMessage" class="badge success message">{{ successMessage }}</span>
        </div>
        <div v-if="submitError" class="error submit-error">{{ submitError }}</div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, onMounted, watch, computed } from 'vue'
import { api } from '../api'
import { useFilters } from '../composables/useFilters'
import { useI18n } from '../composables/useI18n'

// Money is handled in integer cents to avoid floating point drift
const toCents = (value) => Math.round((Number(value) || 0) * 100)

// Two-decimal display matching Inventory.vue; never renders "-0.00"
const formatMoney = (value) => {
  const n = Number(value) || 0
  return (Math.abs(n) < 0.005 ? 0 : n).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  })
}

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

    const currencySymbol = computed(() => {
      return currentCurrency.value === 'JPY' ? '¥' : '$'
    })

    const loading = ref(true)
    const error = ref(null)
    const allForecasts = ref([])
    const inventoryItems = ref([])
    const budget = ref(0)
    const submitting = ref(false)
    const successMessage = ref('')
    const submitError = ref('')

    // Use shared filters
    const { selectedLocation, selectedCategory, getCurrentFilters } = useFilters()

    // Forecasts joined with inventory (only SKUs present in filtered inventory),
    // with shortfall = max(0, forecast - on hand). Only items that are short are candidates.
    const candidates = computed(() => {
      const inventoryBySku = new Map(inventoryItems.value.map(item => [item.sku, item]))
      const result = []
      for (const forecast of allForecasts.value) {
        const inv = inventoryBySku.get(forecast.item_sku)
        if (!inv) continue
        const shortfall = Math.max(0, forecast.forecasted_demand - inv.quantity_on_hand)
        if (shortfall <= 0) continue
        result.push({
          sku: forecast.item_sku,
          name: forecast.item_name,
          forecasted_demand: forecast.forecasted_demand,
          shortfall,
          unit_cost: inv.unit_cost,
          unit_cents: toCents(inv.unit_cost),
          lead_time_days: inv.lead_time_days
        })
      }
      // Largest shortfall first, ties broken by higher forecasted demand
      return result.sort((a, b) => b.shortfall - a.shortfall || b.forecasted_demand - a.forecasted_demand)
    })

    // Cost of restocking every candidate in full (integer cents internally, dollars out)
    const fullRestockCost = computed(() => {
      return candidates.value.reduce((sum, c) => sum + c.shortfall * c.unit_cents, 0) / 100
    })

    // Slider granularity scales with the size of the full restock cost
    const step = computed(() => {
      const total = fullRestockCost.value
      if (total <= 10000) return 100
      if (total <= 100000) return 500
      return 1000
    })

    // Slider max is the full restock cost rounded up to a whole step so it is reachable
    const maxBudget = computed(() => Math.ceil(fullRestockCost.value / step.value) * step.value)

    // Reset to ~50% of max when the range changes (new data or filters); clamp otherwise
    watch(maxBudget, (max) => {
      budget.value = Math.round((max * 0.5) / step.value) * step.value
    })
    watch(budget, (value) => {
      if (value > maxBudget.value) budget.value = maxBudget.value
      if (value < 0) budget.value = 0
    })

    const sliderFill = computed(() => {
      return maxBudget.value > 0 ? Math.min(100, (budget.value / maxBudget.value) * 100) : 0
    })

    // Greedy fill in priority order: full shortfall if it fits the remaining budget,
    // otherwise as many units as still fit. Later (cheaper) items can still be funded
    // after a partial/skipped one.
    // All comparisons use integer cents so floating point error cannot leak into totals.
    const budgetCents = computed(() => Math.max(0, toCents(budget.value)))

    const allocations = computed(() => {
      let remaining = budgetCents.value
      return candidates.value.map(c => {
        let quantity = 0
        if (c.shortfall * c.unit_cents <= remaining) {
          quantity = c.shortfall
        } else if (c.unit_cents > 0) {
          quantity = Math.max(0, Math.floor(remaining / c.unit_cents))
        }
        const lineCents = quantity * c.unit_cents
        remaining -= lineCents
        const coverage = quantity === 0 ? 'none' : quantity < c.shortfall ? 'partial' : 'full'
        return { ...c, quantity, line_cents: lineCents, line_cost: lineCents / 100, coverage }
      })
    })

    const orderedItems = computed(() => allocations.value.filter(a => a.quantity > 0))
    const totalCostCents = computed(() => orderedItems.value.reduce((sum, a) => sum + a.line_cents, 0))
    const totalCost = computed(() => totalCostCents.value / 100)
    const remainingBudget = computed(() => Math.max(0, budgetCents.value - totalCostCents.value) / 100)

    // Identifies the current plan (sku:qty list); used to block duplicate submissions of the same plan
    const planSignature = computed(() => orderedItems.value.map(a => `${a.sku}:${a.quantity}`).join('|'))
    const submittedSignature = ref(null)
    const alreadySubmitted = computed(() => submittedSignature.value !== null && submittedSignature.value === planSignature.value)

    // Any change to the plan clears the previous success message and re-enables ordering
    watch(planSignature, () => {
      successMessage.value = ''
      submittedSignature.value = null
    })

    const coverageClass = (coverage) => {
      return { full: 'success', partial: 'warning', none: 'danger' }[coverage]
    }

    // Only the most recent loadData call may write results (guards against out-of-order responses)
    let loadToken = 0

    const loadData = async () => {
      const token = ++loadToken
      try {
        loading.value = true
        error.value = null
        // Data is reloading, so allow ordering again once it arrives
        submittedSignature.value = null
        const filters = getCurrentFilters()

        const [forecastsData, inventoryData] = await Promise.all([
          api.getDemandForecasts(),
          api.getInventory({
            warehouse: filters.warehouse,
            category: filters.category
          })
        ])

        if (token !== loadToken) return
        allForecasts.value = forecastsData
        inventoryItems.value = inventoryData
      } catch (err) {
        if (token !== loadToken) return
        error.value = t('restocking.loadFailed') + ': ' + err.message
      } finally {
        if (token === loadToken) loading.value = false
      }
    }

    // Expected delivery is a date-only string (parsed as UTC), so format in UTC to avoid day shifts
    const formatDeliveryDate = (dateString) => {
      const date = new Date(dateString)
      if (isNaN(date.getTime())) return dateString
      return date.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        timeZone: 'UTC'
      })
    }

    const placeOrder = async () => {
      if (orderedItems.value.length === 0 || submitting.value) return
      submitting.value = true
      successMessage.value = ''
      submitError.value = ''
      const signature = planSignature.value
      try {
        const order = await api.createRestockingOrder({
          budget: budget.value,
          items: orderedItems.value.map(item => ({ sku: item.sku, quantity: item.quantity }))
        })
        successMessage.value = t('restocking.success', {
          id: order.id,
          date: formatDeliveryDate(order.expected_delivery_date)
        })
        // Block re-submitting the identical plan until it changes
        submittedSignature.value = signature
      } catch (err) {
        const detail = err.response && err.response.data && err.response.data.detail
        submitError.value = t('restocking.submitFailed') + (typeof detail === 'string' ? ': ' + detail : '')
      } finally {
        submitting.value = false
      }
    }

    // Watch for filter changes and reload data
    watch([selectedLocation, selectedCategory], () => {
      loadData()
    })

    onMounted(loadData)

    return {
      t,
      loading,
      error,
      budget,
      step,
      maxBudget,
      sliderFill,
      allocations,
      orderedItems,
      totalCost,
      remainingBudget,
      currencySymbol,
      translateProductName,
      coverageClass,
      submitting,
      alreadySubmitted,
      formatMoney,
      successMessage,
      submitError,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-body {
  padding: 0.5rem 1.5rem 1.5rem;
}

.budget-amount {
  font-size: 2.5rem;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 1rem;
}

.budget-slider {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 8px;
  border-radius: 4px;
  outline: none;
  cursor: pointer;
  /* --fill is the percentage of the track to the left of the thumb */
  background: linear-gradient(to right, #334155 0%, #334155 var(--fill), #e2e8f0 var(--fill), #e2e8f0 100%);
}

.budget-slider:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #0f172a;
  border: 3px solid white;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.4);
}

.budget-slider::-moz-range-thumb {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #0f172a;
  border: 3px solid white;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.4);
}

.budget-slider:focus-visible {
  outline: 2px solid #94a3b8;
  outline-offset: 4px;
}

.slider-scale {
  display: flex;
  justify-content: space-between;
  margin-top: 0.5rem;
  font-size: 0.813rem;
  color: #64748b;
}

.hint {
  margin: 0.75rem 0 0;
  font-size: 0.813rem;
  color: #64748b;
}

.hint.padded {
  padding: 0 1.5rem 1rem;
}

.empty-state {
  padding: 2rem 1.5rem;
  text-align: center;
  color: #64748b;
  font-size: 0.938rem;
}

/* Items the budget cannot reach are visibly de-emphasised */
tr.unfunded td {
  color: #94a3b8;
}

.shortfall-note {
  padding: 0.75rem 1.5rem 0;
  font-size: 0.813rem;
  color: #64748b;
}

.order-actions {
  display: flex;
  align-items: center;
  gap: 1rem;
  padding: 1rem 1.5rem 1.5rem;
}

.btn-primary {
  padding: 0.75rem 1.5rem;
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 8px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: all 0.2s ease;
}

.btn-primary:hover:not(:disabled) {
  background: #334155;
}

.btn-primary:disabled {
  background: #e2e8f0;
  color: #94a3b8;
  cursor: not-allowed;
}

.message {
  text-transform: none;
  font-size: 0.875rem;
}

.submit-error {
  margin: 0 1.5rem 1.5rem;
}
</style>
