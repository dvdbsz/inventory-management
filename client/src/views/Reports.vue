<template>
  <div class="reports">
    <div class="page-header">
      <h2>{{ t('reports.title') }}</h2>
      <p>{{ t('reports.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('reports.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <!-- Quarterly Performance -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('reports.quarterlyPerformance') }}</h3>
        </div>
        <div v-if="quarterlyData.length === 0" class="empty">{{ t('common.noData') }}</div>
        <div v-else class="table-container">
          <table class="reports-table">
            <thead>
              <tr>
                <th>{{ t('reports.quarter') }}</th>
                <th>{{ t('reports.totalOrders') }}</th>
                <th>{{ t('reports.totalRevenue') }}</th>
                <th>{{ t('reports.avgOrderValue') }}</th>
                <th>{{ t('reports.fulfillmentRate') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="q in quarterlyData" :key="q.quarter">
                <td><strong>{{ q.quarter }}</strong></td>
                <td>{{ formatInteger(q.total_orders) }}</td>
                <td>{{ formatMoney(q.total_revenue) }}</td>
                <td>{{ formatMoney(q.avg_order_value) }}</td>
                <td>
                  <span :class="getFulfillmentClass(q.fulfillment_rate)">
                    {{ formatPercent(q.fulfillment_rate) }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Monthly Trends Chart -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('reports.monthlyRevenueTrend') }}</h3>
        </div>
        <div v-if="monthlyData.length === 0" class="empty">{{ t('common.noData') }}</div>
        <div v-else class="chart-container">
          <div class="bar-chart" role="img" :aria-label="t('reports.chartLabel')">
            <div v-for="bar in chartBars" :key="bar.month" class="bar-wrapper">
              <div class="bar-container">
                <div
                  class="bar"
                  :style="{ height: bar.height + 'px' }"
                  :title="bar.label + ': ' + bar.amount"
                  :aria-label="bar.label + ': ' + bar.amount"
                ></div>
              </div>
              <div class="bar-label">{{ bar.label }}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- Month-over-Month Comparison -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('reports.monthOverMonth') }}</h3>
        </div>
        <div v-if="monthlyRows.length === 0" class="empty">{{ t('common.noData') }}</div>
        <div v-else class="table-container">
          <table class="reports-table">
            <thead>
              <tr>
                <th>{{ t('reports.month') }}</th>
                <th>{{ t('reports.orders') }}</th>
                <th>{{ t('reports.revenue') }}</th>
                <th>{{ t('reports.change') }}</th>
                <th>{{ t('reports.growthRate') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in monthlyRows" :key="row.month">
                <td><strong>{{ row.label }}</strong></td>
                <td>{{ formatInteger(row.orders) }}</td>
                <td>{{ formatMoney(row.revenue) }}</td>
                <td>
                  <span v-if="row.hasPrevious" :class="row.changeClass">{{ row.changeText }}</span>
                  <span v-else>-</span>
                </td>
                <td>
                  <span v-if="row.hasPrevious" :class="row.growthClass">{{ row.growthText }}</span>
                  <span v-else>-</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Summary Stats (cover the currently filtered data set) -->
      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.stats.totalRevenue') }}</div>
          <div class="stat-value">{{ formatMoney(totalRevenue) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.stats.avgMonthlyRevenue') }}</div>
          <div class="stat-value">{{ formatMoney(avgMonthlyRevenue) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.stats.totalOrders') }}</div>
          <div class="stat-value">{{ formatInteger(totalOrders) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.stats.bestQuarter') }}</div>
          <div class="stat-value">{{ bestQuarter }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useFilters } from '../composables/useFilters'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

const CHART_MAX_HEIGHT = 200

export default {
  name: 'Reports',
  setup() {
    const { t, currentCurrency, currentLocale } = useI18n()
    const {
      selectedPeriod,
      selectedLocation,
      selectedCategory,
      selectedStatus,
      getCurrentFilters
    } = useFilters()

    const loading = ref(true)
    const error = ref(null)
    const quarterlyData = ref([])
    const monthlyData = ref([])

    const numberLocale = computed(() => (currentLocale.value === 'ja' ? 'ja-JP' : 'en-US'))

    // Only the most recent loadData call may write results (guards against out-of-order responses)
    let reportsToken = 0

    const loadData = async () => {
      const token = ++reportsToken
      loading.value = true
      error.value = null
      try {
        const filters = getCurrentFilters()
        const [quarterly, monthly] = await Promise.all([
          api.getQuarterlyReport(filters),
          api.getMonthlyTrends(filters)
        ])
        if (token !== reportsToken) return
        quarterlyData.value = Array.isArray(quarterly) ? quarterly : []
        monthlyData.value = Array.isArray(monthly) ? monthly : []
      } catch (err) {
        if (token !== reportsToken) return
        error.value = t('reports.loadFailed')
        console.error('Failed to load reports:', err)
      } finally {
        if (token === reportsToken) loading.value = false
      }
    }

    // Summary stats derived from the loaded data
    const totalRevenue = computed(() =>
      monthlyData.value.reduce((sum, m) => sum + (Number(m.revenue) || 0), 0)
    )

    const avgMonthlyRevenue = computed(() =>
      monthlyData.value.length > 0 ? totalRevenue.value / monthlyData.value.length : 0
    )

    const totalOrders = computed(() =>
      monthlyData.value.reduce((sum, m) => sum + (Number(m.order_count) || 0), 0)
    )

    const bestQuarter = computed(() => {
      let best = null
      for (const q of quarterlyData.value) {
        if (!best || q.total_revenue > best.total_revenue) best = q
      }
      return best && best.total_revenue > 0 ? best.quarter : '-'
    })

    // Formatting helpers
    const formatMoney = (amount) =>
      formatCurrencyWithDecimals(Number(amount) || 0, currentCurrency.value, 2)

    const formatInteger = (value) => (Number(value) || 0).toLocaleString(numberLocale.value)

    // Rounds to 1 decimal first so the sign is decided on what is displayed ("+0.0%" can't happen)
    const roundPercent = (value) => {
      const rounded = Math.round((Number(value) || 0) * 10) / 10
      return rounded === 0 ? 0 : rounded
    }

    const formatPercent = (value, signed = false) => {
      const num = roundPercent(value)
      const text = num.toLocaleString(numberLocale.value, {
        minimumFractionDigits: 1,
        maximumFractionDigits: 1
      })
      return (signed && num > 0 ? '+' : '') + text + '%'
    }

    // Convert YYYY-MM into a locale-correct "month year" (en: "Jan 2025", ja: "2025年1月");
    // falls back to the raw string when invalid
    const formatMonth = (monthStr) => {
      const match = /^(\d{4})-(\d{2})$/.exec(String(monthStr))
      if (!match) return String(monthStr ?? '')
      const monthNumber = Number(match[2])
      if (monthNumber < 1 || monthNumber > 12) return String(monthStr)
      return new Intl.DateTimeFormat(numberLocale.value, {
        year: 'numeric',
        month: 'short',
        timeZone: 'UTC'
      }).format(new Date(Date.UTC(Number(match[1]), monthNumber - 1, 1)))
    }

    // YYYY-MM of the calendar month before the given one, or null when invalid
    const previousMonthKey = (monthStr) => {
      const match = /^(\d{4})-(\d{2})$/.exec(String(monthStr))
      if (!match) return null
      const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 2, 1))
      return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`
    }

    const signClass = (value) => (value > 0 ? 'positive-change' : value < 0 ? 'negative-change' : '')

    const getFulfillmentClass = (rate) => {
      if (rate >= 90) return 'badge success'
      if (rate >= 75) return 'badge warning'
      return 'badge danger'
    }

    // Bar chart: max computed once, not per bar
    const maxRevenue = computed(() =>
      monthlyData.value.reduce((max, m) => Math.max(max, Number(m.revenue) || 0), 0)
    )

    const chartBars = computed(() =>
      monthlyData.value.map((m) => {
        const revenue = Number(m.revenue) || 0
        return {
          month: m.month,
          label: formatMonth(m.month),
          amount: formatMoney(revenue),
          height: maxRevenue.value > 0 ? (revenue / maxRevenue.value) * CHART_MAX_HEIGHT : 0
        }
      })
    )

    // Month-over-month rows. Each row is compared with the actual previous calendar month;
    // when that month has no data (e.g. hidden by filters) there is no comparison, never a multi-month jump.
    const monthlyRows = computed(() => {
      const revenueByMonth = new Map(monthlyData.value.map((m) => [m.month, Number(m.revenue) || 0]))
      return monthlyData.value.map((m) => {
        const revenue = Number(m.revenue) || 0
        const previousKey = previousMonthKey(m.month)
        const hasPrevious = previousKey !== null && revenueByMonth.has(previousKey)
        const row = {
          month: m.month,
          label: formatMonth(m.month),
          orders: m.order_count,
          revenue,
          hasPrevious,
          changeText: '',
          growthText: '',
          changeClass: '',
          growthClass: ''
        }
        if (hasPrevious) {
          const previous = revenueByMonth.get(previousKey)
          const change = revenue - previous
          row.changeClass = signClass(change)
          row.changeText = change === 0 ? formatMoney(0) : (change > 0 ? '+' : '-') + formatMoney(Math.abs(change))
          if (previous === 0) {
            row.growthText = t('reports.notAvailable')
            row.growthClass = row.changeClass
          } else {
            const growth = (change / previous) * 100
            row.growthText = formatPercent(growth, true)
            row.growthClass = signClass(roundPercent(growth))
          }
        }
        return row
      })
    })

    // Reload whenever any global filter changes
    watch([selectedPeriod, selectedLocation, selectedCategory, selectedStatus], () => {
      loadData()
    })

    onMounted(loadData)

    return {
      t,
      loading,
      error,
      quarterlyData,
      monthlyData,
      totalRevenue,
      avgMonthlyRevenue,
      totalOrders,
      bestQuarter,
      chartBars,
      monthlyRows,
      formatMoney,
      formatInteger,
      formatPercent,
      getFulfillmentClass
    }
  }
}
</script>

<style scoped>
.reports {
  padding: 0;
}

.card {
  background: white;
  border-radius: 12px;
  padding: 1.5rem;
  margin-bottom: 1.5rem;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.1);
}

.card-header {
  margin-bottom: 1.5rem;
}

.card-title {
  font-size: 1.25rem;
  font-weight: 600;
  color: #0f172a;
  margin: 0;
}

.reports-table {
  width: 100%;
  border-collapse: collapse;
}

.reports-table th {
  background: #f8fafc;
  padding: 0.75rem;
  text-align: left;
  font-weight: 600;
  color: #64748b;
  border-bottom: 2px solid #e2e8f0;
}

.reports-table td {
  padding: 0.75rem;
  border-bottom: 1px solid #e2e8f0;
}

.reports-table tr:hover {
  background: #f8fafc;
}

.empty {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}

.chart-container {
  padding: 2rem 1rem;
  min-height: 300px;
}

.bar-chart {
  display: flex;
  align-items: flex-end;
  justify-content: space-around;
  height: 250px;
  gap: 0.5rem;
}

.bar-wrapper {
  display: flex;
  flex-direction: column;
  align-items: center;
  flex: 1;
  max-width: 80px;
}

.bar-container {
  height: 200px;
  display: flex;
  align-items: flex-end;
  width: 100%;
}

.bar {
  width: 100%;
  background: linear-gradient(to top, #3b82f6, #60a5fa);
  border-radius: 4px 4px 0 0;
  transition: all 0.3s;
  cursor: pointer;
}

.bar:hover {
  background: linear-gradient(to top, #2563eb, #3b82f6);
}

.bar-label {
  font-size: 0.75rem;
  color: #64748b;
  text-align: center;
  transform: rotate(-45deg);
  white-space: nowrap;
  margin-top: 1.5rem;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
  gap: 1rem;
  margin-top: 1.5rem;
}

.stat-card {
  background: white;
  border-radius: 12px;
  padding: 1.5rem;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.1);
  border-left: 4px solid #3b82f6;
}

.stat-label {
  font-size: 0.875rem;
  color: #64748b;
  margin-bottom: 0.5rem;
}

.stat-value {
  font-size: 1.875rem;
  font-weight: 700;
  color: #0f172a;
}

.badge {
  padding: 0.25rem 0.75rem;
  border-radius: 9999px;
  font-size: 0.875rem;
  font-weight: 500;
}

.badge.success {
  background: #dcfce7;
  color: #166534;
}

.badge.warning {
  background: #fef3c7;
  color: #92400e;
}

.badge.danger {
  background: #fee2e2;
  color: #991b1b;
}

.positive-change {
  color: #16a34a;
  font-weight: 600;
}

.negative-change {
  color: #dc2626;
  font-weight: 600;
}

.loading {
  text-align: center;
  padding: 3rem;
  color: #64748b;
}

.error {
  background: #fee2e2;
  color: #991b1b;
  padding: 1rem;
  border-radius: 8px;
  margin: 1rem 0;
}
</style>
